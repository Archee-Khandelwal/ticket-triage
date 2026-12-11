# Customer Support Ticket Triage

An LLM-powered web app that reads customer support tickets and returns a **category, priority (P1–P4), sentiment, routing team and a drafted first reply**, with a dashboard of ticket volume by category and urgency.

**Live demo:** _add Render URL here_
**Accuracy:** _X% category / Y% priority on 20 hand-labeled tickets (run `python eval.py`)_

## Problem
Support teams at food delivery, e-commerce and fintech companies spend hours manually reading, categorizing and routing tickets. Slow triage means slow responses and unhappy customers.

## Features
- Paste a single ticket or upload a CSV batch (column `text`)
- Strict JSON output from the LLM, validated with Pydantic, with automatic retry on malformed output
- Results table with category and priority filters
- Chart.js dashboard: tickets by category and by priority
- All results stored in SQLite

## Tech stack and why
| Layer | Choice | Reason |
|---|---|---|
| Language | Python | Best LLM SDK support; Pydantic for validation |
| Backend | FastAPI | Built-in Pydantic validation, auto API docs at `/docs`, lightweight |
| LLM | Gemini 3.5 Flash-Lite | Free tier, native JSON output mode, fast responses |
| Database | SQLite | Zero setup, single file; would move to PostgreSQL in production |
| Frontend | HTML + JavaScript + Chart.js | No build step, simple to deploy |
| Hosting | Render | Free tier, deploys straight from GitHub |

## Schema
| Field | Allowed values |
|---|---|
| category | Billing, Bug report, Account, Delivery, Other |
| priority | P1 (urgent: money lost, outage, security), P2 (high), P3 (normal), P4 (low) |
| sentiment | Positive, Neutral, Frustrated, Angry |
| team | Payments, Engineering, Account Support, Logistics, General Support |
| reply | 2–3 sentence drafted first response |

## Run locally
```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your Gemini API key in .env
uvicorn main:app --reload   # open http://localhost:8000
```

## API endpoints
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/triage` | Triage one ticket `{"text": "..."}` |
| POST | `/api/triage/batch` | Triage a CSV upload (max 100 rows) |
| GET | `/api/tickets` | All stored tickets |
| GET | `/api/stats` | Counts by category and priority |

## How the LLM output is made reliable
1. One prompt lists every allowed value and asks for JSON only.
2. Gemini's JSON response mode plus `temperature = 0` for consistent labels.
3. Pydantic `Literal` types reject any value outside the schema.
4. On invalid output, the app retries up to 3 times, sending the validation error back to the model.

## Security
- API key is read from environment variables / `.env` via `python-dotenv`, never hard-coded
- `.env` is in `.gitignore`; only `.env.example` (with a placeholder) is committed
- On Render the key is set in the dashboard (`sync: false` in `render.yaml`)
- Parameterized SQL queries prevent SQL injection
- Ticket text is HTML-escaped in the frontend to prevent XSS
- Input limits: 2000 characters per ticket, 100 tickets per CSV

## Edge cases handled
Empty ticket, CSV without a `text` column, non-UTF-8 file, empty CSV, oversized batch, LLM API failure or wrong key, malformed model output, one failing ticket inside a batch.

## Evaluation
`labeled_test.csv` holds 20 hand-labeled tickets kept separate from the 40 sample tickets. `python eval.py` compares model predictions with the labels and prints category and priority accuracy.

## Deployment (Render)
New Web Service, connect the GitHub repo; Render reads `render.yaml`. Add `GEMINI_API_KEY` in the Environment tab.
