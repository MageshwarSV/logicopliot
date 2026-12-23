"""Re-rate OOC copies already sent (2026-12-23): 4S's OOC copy rate was ₹0 when its first copies went
out (16-22 Dec); each copy keeps the rate it was sent at (ooc_charges.rate), so the ₹1 set later did not
reach them. This sets the new rate on the tenant's copies sent from --from, only in months whose invoice
is NOT raised yet (a raised invoice never changes).

Dry run (default): copies per day, old rate -> new rate, the amount.
--apply: updates them and writes a backup file (/root/ooc_rerate_backup_<tenant8>_<time>.json).
--undo <file> --apply: puts the old rates back.

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/ooc_rerate.py
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/ooc_rerate.py --apply
"""
import argparse
import json
import time
from collections import defaultdict
from datetime import date, datetime, timezone

import app.db.base  # noqa: F401 - every model
from app.db.session import SessionLocal
from app.models.invoice import Invoice
from app.models.ooc_copies import OocCharge

ap = argparse.ArgumentParser()
ap.add_argument("--tenant", default="f2e69156-b3a8-4c4f-bcfe-98129f3c9ab7")          # 4S
ap.add_argument("--from", dest="since", default="2026-12-01")
ap.add_argument("--rate", type=float, default=1.0)
ap.add_argument("--undo")
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()
db = SessionLocal()

if a.undo:
    old = json.load(open(a.undo))
    rows = {c.id: c for c in db.query(OocCharge).filter(OocCharge.id.in_(list(old))).all()}
    print(f"undo: {len(rows)} charge(s) back to their old rate{' - APPLYING' if a.apply else ' - dry run'}")
    if a.apply:
        for cid, r in old.items():
            if cid in rows:
                rows[cid].rate = r
        db.commit()
        print("APPLIED undo")
    raise SystemExit

since = datetime.combine(date.fromisoformat(a.since), datetime.min.time(), tzinfo=timezone.utc)
raised = {i.period_start[:7] for i in db.query(Invoice).filter(Invoice.tenant_id == a.tenant).all()}
rows = (db.query(OocCharge).filter(OocCharge.tenant_id == a.tenant, OocCharge.sent_at >= since)
        .order_by(OocCharge.sent_at).all())
todo, kept = [], 0
for c in rows:
    if c.sent_at.strftime("%Y-%m") in raised:
        kept += 1
    elif abs((c.rate or 0) - a.rate) > 1e-9:
        todo.append(c)
by_day = defaultdict(lambda: [0, 0.0])
for c in todo:
    d = by_day[c.sent_at.date().isoformat()]
    d[0] += 1
    d[1] += c.rate or 0
print(f"{'APPLYING' if a.apply else 'dry run, nothing changed'} | {len(rows)} copies sent since {a.since} | "
      f"{len(todo)} to re-rate to ₹{a.rate} | {kept} in a month already invoiced (left alone)")
for day, (n, amt) in sorted(by_day.items()):
    print(f"  {day} | {n} copies | ₹{amt:g} -> ₹{n * a.rate:g}")
print(f"TOTAL ₹{sum(c.rate or 0 for c in todo):g} -> ₹{len(todo) * a.rate:g}")
if a.apply and todo:
    path = f"/root/ooc_rerate_backup_{a.tenant[:8]}_{int(time.time())}.json"
    json.dump({c.id: c.rate for c in todo}, open(path, "w"))
    for c in todo:
        c.rate = a.rate
    db.commit()
    print(f"APPLIED - backup {path} (undo: --undo {path} --apply)")
db.close()
