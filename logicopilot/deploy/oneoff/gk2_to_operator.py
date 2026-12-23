"""GK2 retired (2026-12-23): every active Gate Keeper 2 login becomes an Operator.

Dry run (default) lists them - name, company, shipment types, how many jobs are assigned to them.
--apply changes role gk2 -> operator (nothing else: their shipment types and templates stay).
Prints the user ids it changed; undo = set those ids back to role 'gk2'.

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/gk2_to_operator.py
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/gk2_to_operator.py --apply
"""
import sys

import app.db.base  # noqa: F401 - every model, so the User model's relationships resolve
from app.db.session import SessionLocal
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.user import User

apply = "--apply" in sys.argv
db = SessionLocal()
rows = db.query(User).filter(User.role == "gk2").all()
print(f"{len(rows)} GK2 login(s){' - APPLYING' if apply else ' - dry run, nothing changed'}")
for u in rows:
    t = db.get(Tenant, u.tenant_id) if u.tenant_id else None
    jobs = db.query(Job).filter(Job.assigned_operator_id == u.id).count()
    print(f"  {u.id} | {u.full_name} | {t.name if t else '-'} | active={u.is_active} | "
          f"shipment types={u.assigned_modes or []} | jobs assigned={jobs}")
if apply and rows:
    for u in rows:
        u.role = "operator"
    db.commit()
    print("APPLIED: role gk2 -> operator for", ", ".join(u.id for u in rows))
db.close()
