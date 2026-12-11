import os, csv, io, re, sqlite3, time, threading
from typing import Literal
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from google import genai

# ---- Config: secrets come from environment / .env, never hard-coded ----
load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
if not API_KEY or API_KEY in ("paste_your_key_here", "your_gemini_api_key_here"):
    raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")

client = genai.Client(api_key=API_KEY)
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE_DIR, "tickets.db")
MAX_CHARS = 2000      # limits cost and abuse per ticket
MAX_BATCH = 100       # limits rows per CSV upload

app = FastAPI(title="Ticket Triage Assistant")

# ---- Schema (Pydantic validates the LLM output) ----
class Triage(BaseModel):
    category: Literal["Billing", "Bug report", "Account", "Delivery", "Other"]
    priority: Literal["P1", "P2", "P3", "P4"]
    sentiment: Literal["Positive", "Neutral", "Frustrated", "Angry"]
    team: Literal["Payments", "Engineering", "Account Support", "Logistics", "General Support"]
    reply: str

class TicketIn(BaseModel):
    text: str

PROMPT = """You are a customer support triage assistant.
Read the ticket and return ONLY a JSON object with exactly these keys:
"category": one of "Billing", "Bug report", "Account", "Delivery", "Other"
"priority": "P1" (urgent: money lost, outage, security), "P2" (high), "P3" (normal), "P4" (low / general question)
"sentiment": one of "Positive", "Neutral", "Frustrated", "Angry"
"team": "Payments" for Billing, "Engineering" for Bug report, "Account Support" for Account, "Logistics" for Delivery, "General Support" for Other
"reply": a short, polite first reply to the customer (2-3 sentences)
No markdown, no extra text.

Ticket: {ticket}"""

# ---- SQLite ----
def init_db():
    with sqlite3.connect(DB) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS tickets(
            id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, category TEXT,
            priority TEXT, sentiment TEXT, team TEXT, reply TEXT)""")
init_db()

def save(text, t: Triage):
    # parameterized query (?) -> safe from SQL injection
    with sqlite3.connect(DB) as con:
        cur = con.execute(
            "INSERT INTO tickets(text,category,priority,sentiment,team,reply) VALUES(?,?,?,?,?,?)",
            (text, t.category, t.priority, t.sentiment, t.team, t.reply))
        return cur.lastrowid

# ---- Rate limiter: free tier allows 15 requests/minute ----
MIN_GAP = 60 / 14            # stay just under the limit (~4.3 s between calls)
_lock = threading.Lock()
_last_call = [0.0]

def wait_for_slot():
    with _lock:
        wait = _last_call[0] + MIN_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()

def retry_delay(err_text: str) -> float:
    # Gemini says e.g. "Please retry in 28.5s" -> wait that long (max 60 s)
    m = re.search(r"retry in ([\d.]+)s", err_text)
    return min(float(m.group(1)) + 1, 60) if m else 5

# ---- LLM call with validation + retry ----
def triage(text: str) -> Triage:
    bad_output, last_err = None, None
    for attempt in range(3):
        prompt = PROMPT.format(ticket=text)
        if bad_output:
            prompt += f"\n\nYour previous output was invalid: {bad_output}. Return corrected JSON only."
        wait_for_slot()
        try:
            resp = client.models.generate_content(
                model=MODEL,
                contents=prompt,
                config={"response_mime_type": "application/json", "temperature": 0},
            )
        except Exception as e:          # network error, wrong key, rate limit
            last_err = f"LLM API error: {e}"
            if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                time.sleep(retry_delay(str(e)))   # rate limited: wait as long as Gemini asks
            else:
                time.sleep(2 ** (attempt + 1))    # other errors: back off 2s, 4s
            continue
        try:
            return Triage.model_validate_json(resp.text or "")
        except ValidationError as e:    # malformed / invalid JSON from the model
            bad_output = last_err = str(e)[:300]
    raise HTTPException(502, f"Could not triage ticket after 3 attempts. {last_err}")

# ---- Endpoints ----
@app.post("/api/triage")
def triage_one(t: TicketIn):
    text = t.text.strip()[:MAX_CHARS]
    if not text:
        raise HTTPException(400, "Ticket text is empty")
    r = triage(text)
    return {"id": save(text, r), "text": text, **r.model_dump()}

@app.post("/api/triage/batch")
async def triage_batch(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        content = raw.decode("utf-8-sig")   # also strips Excel's BOM
    except UnicodeDecodeError:
        raise HTTPException(400, "File must be a UTF-8 encoded CSV")
    reader = csv.DictReader(io.StringIO(content))
    cols = {(f or "").strip().lower(): f for f in (reader.fieldnames or [])}
    if "text" not in cols:
        raise HTTPException(400, "CSV must have a 'text' column")
    texts = [(row.get(cols["text"]) or "").strip()[:MAX_CHARS] for row in reader]
    texts = [t for t in texts if t]
    if not texts:
        raise HTTPException(400, "No tickets found in the CSV")
    if len(texts) > MAX_BATCH:
        raise HTTPException(400, f"Too many tickets: max {MAX_BATCH} per upload")
    out = []
    for text in texts:
        try:
            r = triage(text)
            out.append({"id": save(text, r), "text": text, **r.model_dump()})
        except HTTPException as e:      # one bad ticket doesn't kill the batch
            out.append({"text": text, "error": e.detail})
    return out

@app.get("/api/tickets")
def list_tickets():
    with sqlite3.connect(DB) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY id DESC")]

@app.delete("/api/tickets")
def clear_tickets():
    with sqlite3.connect(DB) as con:
        con.execute("DELETE FROM tickets")
        con.execute("DELETE FROM sqlite_sequence WHERE name='tickets'")  # restart IDs at 1
    return {"deleted": True}

@app.get("/api/stats")
def stats():
    with sqlite3.connect(DB) as con:
        cat = dict(con.execute("SELECT category, COUNT(*) FROM tickets GROUP BY category").fetchall())
        pri = dict(con.execute("SELECT priority, COUNT(*) FROM tickets GROUP BY priority").fetchall())
    return {"category": cat, "priority": pri}

app.mount("/", StaticFiles(directory=os.path.join(BASE_DIR, "static"), html=True), name="static")
