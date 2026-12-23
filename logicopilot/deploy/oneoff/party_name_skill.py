"""Party name skill (2026-12-23): the documents print a short name (e.g. "NOKIA CHENNAI") that Auto ERP
cannot match, so it guessed a wrong Party and the ERP refused it. This makes two live fixed value
skills on one template, for that printed name: Party (ERP Consignee Name) = the ERP name, and Party
Branch (ERP Importer Address / Branch Code) = its branch. Same as Settings > Fixed value skills > New,
saved by a Manager (live at once), with history. Needs 6f6d422d (a client skill also matches the
printed name).

Dry run (default): the template, the two skills, a skill already there, and the unsent jobs it would set.
--apply: creates them live and sets the unsent jobs now (refresh, as the screen's Save does).
Undo: stop or delete the two skills on Fixed value skills (the jobs get their values back).

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/party_name_skill.py
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/party_name_skill.py --apply
Other names: --client "X" --party "Y" --branch "Z" --template "4S - Air Import"
"""
import argparse
from types import SimpleNamespace

import app.db.base  # noqa: F401 - every model
from app.core import fixed_value_skills as fvs
from app.core.skill_party import client_key
from app.db.session import SessionLocal
from app.models.custom_field import CustomField
from app.models.fixed_value_skill import FixedValueSkill
from app.models.job import Job
from app.models.template_group import TemplateGroup

ap = argparse.ArgumentParser()
ap.add_argument("--tenant", default="f2e69156-b3a8-4c4f-bcfe-98129f3c9ab7")          # 4S
ap.add_argument("--template", default="4S - Air Import")
ap.add_argument("--client", default="NOKIA CHENNAI")
ap.add_argument("--party", default="NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED")
ap.add_argument("--branch", default="ORAGADAM")
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()

PARTY, BRANCH = "ERP Consignee Name", "ERP Importer Address / Branch Code"
who = SimpleNamespace(full_name="Cargora support (party name skill script)", role="manager")
db = SessionLocal()
grp = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == a.tenant, TemplateGroup.name == a.template).one_or_none()
if grp is None:
    raise SystemExit(f"Template {a.template!r} not found for this tenant - nothing done")
have = {c.label_name for c in db.query(CustomField).filter(CustomField.group_id == grp.id,
                                                            CustomField.label_name.in_((PARTY, BRANCH))).all()}
wanted = [(PARTY, "Party", a.party)] + ([(BRANCH, "Party Branch", a.branch)] if a.branch else [])
missing = [f for f, _d, _v in wanted if f not in have]
if missing:
    raise SystemExit(f"Template {a.template} has no field {missing} - nothing done")
ck = client_key(a.client)
print(f"{'APPLYING' if a.apply else 'dry run, nothing changed'} | template {grp.name} ({grp.id}) | client {a.client!r} (key {ck!r})")
for field, disp, value in wanted:
    old = db.query(FixedValueSkill).filter(FixedValueSkill.tenant_id == a.tenant, FixedValueSkill.group_id == grp.id,
                                           FixedValueSkill.field == field, FixedValueSkill.client_key == ck,
                                           FixedValueSkill.status != "stopped").all()
    print(f"  skill: {disp} = {value!r}" + (f"   ALREADY THERE: {[(s.id, s.value, s.status) for s in old]}" if old else ""))

jobs = (db.query(Job).filter(Job.tenant_id == a.tenant, Job.group_id == grp.id, Job.erp_submitted_at.is_(None),
                             Job.ai_submitted_at.is_(None), Job.status.in_(("extracted", "possible_duplicate")))
        .order_by(Job.created_at.desc()).limit(fvs.REFRESH_JOBS).all())
hit = [j for j in jobs if ck in (fvs.job_levels(db, j).get("client_keys") or ())]
print(f"  unsent jobs printing this name: {len(hit)} " + ", ".join(j.reference or j.id for j in hit))

if a.apply:
    made = []
    for field, disp, value in wanted:
        s = FixedValueSkill(tenant_id=a.tenant, created_by_name=fvs._who(who), **fvs.clean({
            "direction": "", "group_id": grp.id, "branch": "", "client": a.client, "target": "field",
            "field": field, "field_display": disp, "value": value, "mode": "always",
            "note": f'Documents print only "{a.client}"; the ERP Party is {a.party}' + (f", branch {a.branch}" if a.branch else "")}))
        db.add(s)
        db.flush()
        fvs.record(db, s, "created", who)
        s.status, s.approved_by_name, s.approved_at, s.review = "live", fvs._who(who), fvs._now(), ""
        fvs.record(db, s, "approved", who)
        db.flush()
        made.append(s)
    db.commit()     # live at once - before the (slow) refresh, so a Retry pressed meanwhile already sees them
    print("APPLIED: skills", ", ".join(s.id for s in made), "- live now; setting the unsent jobs ...")
    changed = sum(fvs.refresh_open_jobs(db, s) for s in made)
    db.commit()
    print(f"done: job values set on {changed} job(s)")
db.close()
