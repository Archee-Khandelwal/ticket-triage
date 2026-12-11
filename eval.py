import csv
from main import triage

rows = list(csv.DictReader(open("labeled_test.csv", encoding="utf-8")))
cat_ok = pri_ok = done = 0
print(f"Evaluating {len(rows)} tickets (about 4 s each because of the free-tier rate limit)...\n")
for i, r in enumerate(rows, 1):
    try:
        t = triage(r["text"])
    except Exception as e:
        print(f"{i:2}. SKIPPED (API error): {str(e)[:80]}")
        continue
    done += 1
    cat_ok += t.category == r["category"]
    pri_ok += t.priority == r["priority"]
    mark = "OK " if t.category == r["category"] else "X  "
    print(f'{i:2}. {mark}{r["category"]:11} -> {t.category:11} | {r["priority"]} -> {t.priority}')

if done:
    print(f"\nEvaluated {done}/{len(rows)} tickets")
    print(f"Category accuracy: {cat_ok/done:.0%}")
    print(f"Priority accuracy: {pri_ok/done:.0%}")
