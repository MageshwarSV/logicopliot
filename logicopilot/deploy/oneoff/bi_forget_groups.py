"""Forget a customer's linked WhatsApp phone and its groups (2026-12-23, Cargora BI Snapshots).

BI Snapshots now go to PEOPLE from Cargora's official number; the linked-phone groups are no longer
on the screens. This unlinks the phone (the worker logs it out - it leaves the phone's Linked
devices) and deletes the group names Cargora saved from it, and takes those groups out of every
schedule. People, schedules and the Sent log stay.

Dry run (default): counts only - no group names are printed.
--apply: does it.

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/bi_forget_groups.py
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/bi_forget_groups.py --apply
"""
import argparse

import app.db.base  # noqa: F401 - every model
from app.core import bi_whatsapp
from app.db.session import SessionLocal
from app.models.bi_whatsapp import BiChannel, BiDestination, BiSchedule

ap = argparse.ArgumentParser()
ap.add_argument("--tenant", default="f2e69156-b3a8-4c4f-bcfe-98129f3c9ab7")          # 4S
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()

db = SessionLocal()
ch = (db.query(BiChannel).filter(BiChannel.tenant_id == a.tenant, BiChannel.kind == bi_whatsapp.KIND).first())
groups = (db.query(BiDestination).filter(BiDestination.tenant_id == a.tenant, BiDestination.kind != "person").all())
ids = {g.id for g in groups}
schedules = [s for s in db.query(BiSchedule).filter(BiSchedule.tenant_id == a.tenant) if ids & set(s.destination_ids or [])]
print(f"linked phone   {'yes, status ' + ch.status if ch and ch.status != 'off' else 'no'}")
print(f"saved groups   {len(groups)} ({sum(1 for g in groups if g.ticked)} ticked)")
print(f"schedules that name a group  {len(schedules)}")
if not a.apply:
    print("DRY RUN - nothing changed. Add --apply.")
    raise SystemExit(0)

if ch is not None and ch.status != "off":
    bi_whatsapp.disconnect(db, a.tenant)      # logout on the phone when the worker is running; forget the login
for s in schedules:
    s.destination_ids = [i for i in (s.destination_ids or []) if i not in ids]
for g in groups:
    db.delete(g)
db.commit()
db.refresh(ch) if ch is not None else None
print(f"done: {len(groups)} group names deleted, {len(schedules)} schedule(s) updated, "
      f"phone {'unlinking' if ch is not None and ch.status == 'disconnecting' else 'forgotten'}")
