"""Add-on usage billing (2026-12-23): record the uses that happened before the recording existed.

  - Ex-Bond: every Ex-Bond BOE item that finished "done" with a job number (not a dry run) -> one
    ERP entry, dated when it finished.
  - Bond Documents: every job with a saved bond pack (jobs.bond_state) -> 3 pages, dated when it
    was saved.

Only writes addon_usage rows (one per item / job; rows already there are skipped). It changes no
bill by itself: a customer is billed for them only once Finance sets "Usage based" and an add-on
start date on Pricing & Plans. Undo = delete the printed addon_usage ids.

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/addon_usage_backfill.py
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/addon_usage_backfill.py --apply
"""
import sys
from datetime import datetime, timezone

import app.db.base  # noqa: F401 - every model
from app.db.session import SessionLocal
from app.models.addon_usage import BOND_PACK, BOND_PACK_PAGES, EXBOND, AddonUsage
from app.models.job import Job
from app.models.mail_table_run import MailTableRun, MailTableRunItem
from app.models.tenant import Tenant

apply = "--apply" in sys.argv
db = SessionLocal()
have = {(k, r) for k, r in db.query(AddonUsage.kind, AddonUsage.ref).all()}
todo = []

items = (db.query(MailTableRunItem, MailTableRun).join(MailTableRun, MailTableRun.id == MailTableRunItem.run_id)
         .filter(MailTableRunItem.status == "done").all())
for item, run in items:
    res = (item.result or "").strip()
    if not res or res.startswith("DRY RUN") or not run.tenant_id or (EXBOND, item.id) in have:
        continue
    todo.append((run.tenant_id, EXBOND, item.id, 1, item.finished_at or item.updated_at, f"{item.group_key} -> {res}"))

for job in db.query(Job).filter(Job.bond_state.isnot(None)).all():
    if (BOND_PACK, job.id) in have:
        continue
    raw = (job.bond_state or {}).get("saved_at")
    try:
        at = datetime.fromisoformat(raw) if raw else job.updated_at
    except ValueError:
        at = job.updated_at
    todo.append((job.tenant_id, BOND_PACK, job.id, BOND_PACK_PAGES, at, job.reference or job.id))

names = {t.id: t.name for t in db.query(Tenant).all()}
print(f"{len(todo)} use(s) to record{' - APPLYING' if apply else ' - dry run, nothing changed'}")
for tid, kind, ref, qty, at, what in sorted(todo, key=lambda x: (x[1], x[4] or datetime.min.replace(tzinfo=timezone.utc))):
    print(f"  {kind:9} | {names.get(tid, tid)} | {at:%Y-%m-%d %H:%M} | qty {qty} | {what}")
by = {}
for tid, kind, *_rest in todo:
    by[(names.get(tid, tid), kind)] = by.get((names.get(tid, tid), kind), 0) + (_rest[1])
for (n, k), q in sorted(by.items()):
    print(f"TOTAL {n} | {k} | {q} {'pages' if k == BOND_PACK else 'entries'}")
if apply and todo:
    rows = [AddonUsage(tenant_id=tid, kind=kind, ref=ref, quantity=qty, used_at=at) for tid, kind, ref, qty, at, _ in todo]
    db.add_all(rows)
    db.commit()
    print("APPLIED: addon_usage ids", ", ".join(r.id for r in rows))
db.close()
