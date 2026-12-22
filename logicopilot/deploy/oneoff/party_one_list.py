"""One-off: move a tenant from per-template party / quotation lists to ONE shared list, check that
every stored key still gives each template the same answer (shadow), and switch only if it does.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/party_one_list.py "4S Logistics"            dry run
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/party_one_list.py "4S Logistics" --apply    save + switch if clean
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/party_one_list.py "4S Logistics" --undo <backup.json> [--apply]

The per-template rows are never changed or deleted: undo sets party_master_scope back to
'template' (every template reads its own list again, exactly as before) and removes the copied rows.
Needs migration zzzzzzzzzpartylist01 (list keys + a template's own answer).

How the lists are combined (6 tables: party name / branch / address, quotation name / branch /
address):
  * Answers are compared ignoring case, spaces and line breaks ("CHENNAI" = "chennai").
  * ERP Quotation Branch is a LIST: every branch any template has for a quotation name is kept.
  * Other tables: one shared answer per key - the one most templates give (then: not ending in a
    comma, then the newest). For a quotation name (Erp Entry Name: document forwarder -> customer,
    which depends on the Shipment Type) a template that gives a different answer keeps it as its
    OWN answer (scope_group_id), so nothing changes for it.
  * Roles (party tables): India parties -> importer (import template) / exporter (export one);
    foreign ones -> supplier / consignee (kept, not offered as the importer - decision C, 20 Dec).
Shadow: per template, every active key's answer before vs after. "Same" = the same answer
(ignoring case/spaces), or one of the answers the template already had for that key.
"""
import functools
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import app.db.base  # noqa: F401 - registers every model
from sqlalchemy import insert

from app.core.party_master import PARTY_KINDS, ROLE_KINDS, SCOPED_KINDS, roles_text
from app.core.reference_cache import lookup_reference, normalize_key
from app.db.session import SessionLocal
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant

print = functools.partial(print, flush=True)   # noqa: A001 - show progress over ssh
APPLY = "--apply" in sys.argv
INDIA = {"INDIA", "IN", "IND", ""}
LIST_KINDS = {"q_branch"}
args = [a for a in sys.argv[1:] if not a.startswith("--")]
db = SessionLocal()


def same(a) -> str:
    return " ".join(str(a or "").upper().split())


def is_export(g) -> bool:
    return "export" in (g.mode or g.name or "").lower()


def key_of(r):
    return (r.match_value_1 or "", r.match_value_2 or "", r.match_value_3 or "", r.match_value_4 or "")


try:
    tenant = db.query(Tenant).filter(Tenant.name == args[0]).one()
    print(f"tenant {tenant.name}: scope now {tenant.party_master_scope!r}")

    if "--undo" in sys.argv:
        data = json.loads(Path(sys.argv[sys.argv.index("--undo") + 1]).read_text())
        assert data["tenant_id"] == tenant.id
        tenant.party_master_scope = data["old_scope"]
        n, ids = 0, data["new_ids"]
        for i in range(0, len(ids), 5000):
            n += db.query(Ref).filter(Ref.id.in_(ids[i:i + 5000]), Ref.owner_tenant_id == tenant.id).delete(
                synchronize_session=False)
        print(f"scope -> {data['old_scope']!r}; copied rows removed: {n}")
        if APPLY:
            db.commit(); print("UNDONE")
        else:
            db.rollback(); print("DRY RUN - nothing saved")
        sys.exit(0)

    if tenant.party_master_scope == "tenant":
        print("already on one shared list - nothing to do"); sys.exit(0)
    if db.query(Ref.id).filter(Ref.owner_tenant_id == tenant.id).first():
        print("STOP: this tenant already has shared rows - look at them first"); sys.exit(1)

    fields = [(cf, g) for cf, g in (db.query(CustomField, TemplateGroup)
                                    .join(TemplateGroup, TemplateGroup.id == CustomField.group_id)
                                    .filter(TemplateGroup.tenant_id == tenant.id).all())
              if (cf.label_name or "").strip().lower() in PARTY_KINDS]
    kind_of = {cf.id: PARTY_KINDS[cf.label_name.strip().lower()] for cf, _ in fields}
    print("templates:", ", ".join(sorted({g.name for _, g in fields})))
    old_rows = {cf.id: db.query(Ref).filter(Ref.custom_field_id == cf.id).all() for cf, _ in fields}

    # India / foreign, from the party name rows (match_value_2 = country)
    name_country = defaultdict(set)
    for cf, _ in fields:
        if kind_of[cf.id] == "name":
            for r in old_rows[cf.id]:
                c = normalize_key(r.match_value_2)
                name_country[normalize_key(r.match_value_1)].add(c)
                name_country[normalize_key(r.resolved_value)].add(c)

    def foreign(kind, r):
        if kind == "name":
            return normalize_key(r.match_value_2) not in INDIA
        if kind == "address":
            return normalize_key(r.match_value_3) not in INDIA
        if kind == "branch":
            cs = name_country.get(normalize_key(r.match_value_1))
            return bool(cs) and not (cs & INDIA)
        return False

    # ---- gather: (kind, key) -> per template: answers; plus row extras
    per = defaultdict(lambda: defaultdict(list))          # (kind,key) -> group_id -> [rows]
    gname = {}
    for cf, g in fields:
        gname[g.id] = g.name
        for r in old_rows[cf.id]:
            if r.resolved_value and r.resolved_value.strip():
                per[(kind_of[cf.id], key_of(r))][g.id].append((r, g))

    shared, own = [], []          # rows to write
    stats = Counter()
    answer = {}                    # (kind,key,group_id) -> set of same() answers the template reads after
    for (kind, key), by_group in per.items():
        allrows = [x for rows in by_group.values() for x in rows]
        roles = set()
        for r, g in allrows:
            if kind in ROLE_KINDS:
                roles.add(("consignee" if is_export(g) else "supplier") if foreign(kind, r)
                          else ("exporter" if is_export(g) else "importer"))
        extra = {"gstin": next((r.gstin for r, _ in allrows if r.gstin), None),
                 "details": next((r.details for r, _ in allrows if r.details), None)}

        def base(value, active, scope=None):
            return {"custom_field_id": None, "mark_id": None, "owner_tenant_id": tenant.id, "party_kind": kind,
                    "party_roles": roles_text(roles), "details": extra["details"], "gstin": extra["gstin"],
                    "scope_group_id": scope, "match_value_1": key[0], "match_value_2": key[1],
                    "match_value_3": key[2], "match_value_4": key[3], "resolved_value": value, "is_active": active}

        if kind in LIST_KINDS:
            values = {}
            for r, _ in sorted(allrows, key=lambda x: x[0].updated_at or x[0].created_at):
                k = same(r.resolved_value)
                prev = values.get(k)
                values[k] = (r.resolved_value.strip(), (prev[1] if prev else False) or r.is_active)
            for v, active in values.values():
                shared.append(base(v, active))
            for gid in by_group:
                answer[(kind, key, gid)] = set(values)
            stats[f"{kind} list keys"] += 1
            continue

        # one answer per template: its own (if it had several, the most recent)
        tmpl = {}
        for gid, rows in by_group.items():
            rows = sorted(rows, key=lambda x: (x[0].is_active, x[0].updated_at or x[0].created_at), reverse=True)
            tmpl[gid] = rows[0][0]
        votes = Counter(same(r.resolved_value) for r in tmpl.values())
        newest = {}
        for r in tmpl.values():
            newest.setdefault(same(r.resolved_value), r)
        pick = max(votes, key=lambda v: (votes[v], not v.endswith(","),
                                         newest[v].updated_at or newest[v].created_at))
        active = any(r.is_active for r, _ in allrows if same(r.resolved_value) == pick)
        shared.append(base(newest[pick].resolved_value.strip(), active))
        if len(votes) > 1:
            stats[f"{kind} keys with different answers"] += 1
        for gid, r in tmpl.items():
            if same(r.resolved_value) != pick and kind in SCOPED_KINDS:
                own.append(base(r.resolved_value.strip(), r.is_active, gid))
                answer[(kind, key, gid)] = {same(r.resolved_value)}
                stats[f"{kind} own answers"] += 1
                print(f"   own answer  {gname[gid]:18} {key[0][:45]!r} -> {r.resolved_value.strip()[:45]!r}"
                      f"   (shared: {newest[pick].resolved_value.strip()[:40]!r})")
            else:
                answer[(kind, key, gid)] = {pick}

    print("\nshared list to be:", len(shared), "rows +", len(own), "template-own answers")
    for k, n in sorted(stats.items()):
        print(f"   {k}: {n}")

    # ---- shadow: per template, every ACTIVE key, before vs after
    shared_by_key = {(x["party_kind"], (x["match_value_1"], x["match_value_2"], x["match_value_3"],
                                        x["match_value_4"])): x for x in shared}
    diff, samples, hidden, added_branches = Counter(), [], Counter(), Counter()
    for (kind, key), by_group in per.items():
        for gid, rows in by_group.items():
            before = {same(r.resolved_value) for r, _ in rows if r.is_active}
            if not before:
                continue
            after = answer[(kind, key, gid)]
            if kind in LIST_KINDS:
                if not before <= after:
                    diff[f"{gname[gid]}/{kind}"] += 1
                added_branches[gname[gid]] += len(after - before)
                continue
            if not (after & before):
                diff[f"{gname[gid]}/{kind}"] += 1
                if len(samples) < 25:
                    samples.append((gname[gid], kind, key[0][:40], sorted(before)[0][:35], sorted(after)[0][:35]))
            if kind in ROLE_KINDS:
                g = next(g for _, g in rows)
                role = "exporter" if is_export(g) else "importer"
                r0 = shared_by_key[(kind, key)]
                if r0["party_roles"] and f",{role}," not in r0["party_roles"]:
                    hidden[f"{gname[gid]}/{kind}"] += 1
    print("\nSHADOW - answers that would change:", dict(diff) or "none")
    for s in samples:
        print("   ", s)
    print("quotation branches a template newly sees (from another template):", dict(added_branches) or "none")
    print("foreign companies no longer offered as importer/exporter (decision C):", dict(hidden) or "none")

    # ---- write inside the transaction, switch, then ask the REAL lookup code
    t0 = time.time()
    before_max = db.query(Ref.id).order_by(Ref.id.desc()).limit(1).scalar() or 0
    payload = shared + own
    for i in range(0, len(payload), 5000):
        db.execute(insert(Ref), payload[i:i + 5000])
    old_scope = tenant.party_master_scope
    tenant.party_master_scope = "tenant"
    db.flush()
    db.info.pop("party_scope", None); db.info.pop("party_owner", None)
    new_ids = [i for (i,) in db.query(Ref.id).filter(Ref.owner_tenant_id == tenant.id, Ref.id > before_max)]
    print(f"\ncopied rows: {len(new_ids)} ({time.time() - t0:.0f}s)")

    bad = tested = 0
    rnd = random.Random(7)
    for cf, g in fields:
        kind = kind_of[cf.id]
        if kind in LIST_KINDS:
            continue
        keys = sorted({key_of(r) for r in old_rows[cf.id] if r.is_active and r.resolved_value})
        for key in rnd.sample(keys, min(200, len(keys))):
            expect = answer.get((kind, key, g.id))
            got = lookup_reference(db, cf.id, list(key), fuzzy=bool(cf.fuzzy_match))
            role_hidden = False
            if got is None and kind in ROLE_KINDS:
                role_hidden = True       # foreign party not offered as importer/exporter (decision C)
            tested += 1
            if not role_hidden and expect and same(got) not in expect and not cf.fuzzy_match:
                bad += 1
                if bad <= 8:
                    print("   real lookup differs:", g.name, kind, key[0][:40], repr(got)[:40], sorted(expect)[:1])
    print(f"real lookup code, switch on: {tested} keys tested, {bad} differ")

    clean = not diff and bad == 0
    print("\nSHADOW CLEAN" if clean else "\nSHADOW NOT CLEAN - not switching")
    if APPLY and clean:
        f = Path(f"/root/party_one_list_backup_{tenant.id[:8]}_{int(time.time())}.json")
        f.write_text(json.dumps({"tenant_id": tenant.id, "old_scope": old_scope, "new_ids": new_ids}))
        db.commit()
        print(f"APPLIED - {tenant.name} now reads one shared list. undo file: {f}")
    else:
        db.rollback()
        print("DRY RUN - nothing saved" if not APPLY else "nothing saved")
finally:
    db.rollback()
    db.close()
