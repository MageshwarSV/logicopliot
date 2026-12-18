"""Which screens read the most from the database - per API route, the last few hours.

Read-only. Run on the app server, from the backend folder, with the app's Python:

    ssh cargora-app "cd /root/logicopilot/logicopilot/backend && venv/bin/python - 4" < logicopilot/deploy/db-load.py

The number after "-" is how many hours back (default 4). Counted by app/core/db_load.py: for
every request, the rows its SELECTs brought back and cells (rows x columns); "bg:<role>" is work
outside a request (extraction, mail, ERP robot). Cells are the best guide to bytes sent.
"""
import sys

sys.path.insert(0, ".")
from app.core import db_load  # noqa: E402

hours = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 4
rows = db_load.read(hours=hours)
if not rows:
    print("no counts yet (Redis not reachable, or nothing recorded in that window)")
    sys.exit(0)
total = sum(r["cells"] for r in rows) or 1
print(f"last {hours} h - heaviest screens first")
print(f"{'cells %':>7} {'cells':>13} {'rows':>11} {'calls':>8} {'cells/call':>11}  route")
for r in rows[:30]:
    per = r["cells"] // max(r["calls"], 1)
    print(f"{100 * r['cells'] / total:6.1f}% {r['cells']:>13,} {r['rows']:>11,} {r['calls']:>8,} {per:>11,}  {r['route']}")
