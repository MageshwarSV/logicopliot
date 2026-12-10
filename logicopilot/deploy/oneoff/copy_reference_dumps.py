"""One-off: copy the reference dumps (custom_field_reference_values) of one tenant's templates into
another tenant's templates on the SAME server.

Why: "Duplicate template" (to another tenant) copies documents, marks and custom fields but never
the dumps - importer / exporter masters, branch codes, CTH, ports ... (see duplicate_group's
docstring). A new tenant set up that way starts with every lookup table empty. This fills them.

How it pairs things:
  - templates: by mode (Air Import -> Air Import ...); each tenant must have exactly one template
    per mode, or name the pairs yourself with --pair "<source template>=<target template>".
  - tables: a source CUSTOM FIELD's rows go to the target template's custom field with the same
    label_name; a source MARK's rows go to the target mark with the same document name + label.
    A table with no unique counterpart is reported and skipped.
Every column is copied as it is - the 4 match values, the value, GSTIN and active / inactive -
only the owner (custom_field_id / mark_id) changes. Nothing on the source is touched.

Safe by default:
  - DRY RUN unless --apply: everything is inserted inside a transaction and rolled back, and the
    counts are printed.
  - a target table that already has rows is SKIPPED (never merged, never overwritten).

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/copy_reference_dumps.py \
      --from-tenant "4S Logistics" --to-tenant "ABC Customs & Logistics"
  ... add --apply to really write it.
"""
import argparse
import sys
from collections import defaultdict

import app.main  # noqa: F401 - loads every model
from sqlalchemy import func, insert
from app.db.session import SessionLocal
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.field_mark import FieldMark
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant

CHUNK = 5000
COPY_COLS = [c.name for c in Ref.__table__.columns if c.name not in ("id", "custom_field_id", "mark_id")]


def tenant(db, name_or_id: str) -> Tenant:
    t = db.get(Tenant, name_or_id) or db.query(Tenant).filter(Tenant.name == name_or_id).one_or_none()
    if t is None:
        sys.exit(f"tenant not found: {name_or_id!r}")
    return t


def group_pairs(db, src_t: Tenant, dst_t: Tenant, pairs: list[str]) -> list[tuple[TemplateGroup, TemplateGroup]]:
    if pairs:
        out = []
        for p in pairs:
            s, _, d = p.partition("=")
            sg = db.query(TemplateGroup).filter_by(tenant_id=src_t.id, name=s.strip()).one_or_none()
            dg = db.query(TemplateGroup).filter_by(tenant_id=dst_t.id, name=d.strip()).one_or_none()
            if sg is None or dg is None:
                sys.exit(f"--pair {p!r}: template not found on {'source' if sg is None else 'target'}")
            out.append((sg, dg))
        return out
    by_mode = defaultdict(lambda: ([], []))
    for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id.in_([src_t.id, dst_t.id])).all():
        by_mode[g.mode][0 if g.tenant_id == src_t.id else 1].append(g)
    out = []
    for mode, (ss, ds) in sorted(by_mode.items()):
        if len(ss) == 1 and len(ds) == 1:
            out.append((ss[0], ds[0]))
        else:
            print(f"  ! mode {mode}: {len(ss)} source / {len(ds)} target templates - name them with --pair; skipped")
    return out


def owners(db, group: TemplateGroup) -> dict[tuple, str]:
    """(kind, key) -> owner id, for every custom field and mark of the template. Keys that are not
    unique within the template map to None (ambiguous)."""
    out: dict[tuple, str | None] = {}

    def put(k, v):
        out[k] = None if k in out else v

    for cf in db.query(CustomField).filter(CustomField.group_id == group.id).all():
        put(("cf", cf.label_name), cf.id)
    docs = {d.id: d.name for d in db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id).all()}
    for m in db.query(FieldMark).filter(FieldMark.document_id.in_(list(docs) or [""])).all():
        put(("mark", f"{docs[m.document_id]} > {m.label_name}"), m.id)
    return out


def count(db, owner_col, owner_id) -> int:
    return db.query(func.count(Ref.id)).filter(owner_col == owner_id).scalar() or 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-tenant", required=True)
    ap.add_argument("--to-tenant", required=True)
    ap.add_argument("--pair", action="append", default=[], help='"<source template>=<target template>"')
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    db = SessionLocal()
    try:
        src_t, dst_t = tenant(db, a.from_tenant), tenant(db, a.to_tenant)
        if src_t.id == dst_t.id:
            sys.exit("source and target are the same tenant")
        print(f"{'APPLY' if a.apply else 'DRY RUN'}: {src_t.name} -> {dst_t.name}")
        total = 0
        for sg, dg in group_pairs(db, src_t, dst_t, a.pair):
            print(f"\n== {sg.name}  ->  {dg.name}")
            s_own, d_own = owners(db, sg), owners(db, dg)
            for (kind, key), sid in sorted(s_own.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
                if sid is None:
                    continue
                col = Ref.custom_field_id if kind == "cf" else Ref.mark_id
                n = count(db, col, sid)
                if not n:
                    continue
                did = d_own.get((kind, key), "missing")
                if did in ("missing", None):
                    print(f"   SKIP {kind:4} {key}: {n} rows - target has {'no' if did == 'missing' else 'more than one'} field with this name")
                    continue
                have = count(db, col, did)
                if have:
                    print(f"   SKIP {kind:4} {key}: target already has {have} rows (source {n}) - left as it is")
                    continue
                copied = 0
                q = db.query(Ref).filter(col == sid).order_by(Ref.id)
                last = 0
                while True:
                    batch = q.filter(Ref.id > last).limit(CHUNK).all()
                    if not batch:
                        break
                    rows = []
                    for r in batch:
                        row = {c: getattr(r, c) for c in COPY_COLS}
                        row["custom_field_id"] = did if kind == "cf" else None
                        row["mark_id"] = did if kind == "mark" else None
                        rows.append(row)
                    db.execute(insert(Ref), rows)
                    copied += len(rows)
                    last = batch[-1].id
                inactive = db.query(func.count(Ref.id)).filter(col == sid, Ref.is_active.is_(False)).scalar() or 0
                gst = db.query(func.count(Ref.id)).filter(col == sid, Ref.gstin.isnot(None)).scalar() or 0
                print(f"   COPY {kind:4} {key}: {copied} rows  (with GSTIN {gst}, inactive {inactive})")
                total += copied
        db.flush()
        print(f"\nTOTAL rows {'copied' if a.apply else 'that would be copied'}: {total}")
        if a.apply:
            db.commit()
            print("committed.")
        else:
            db.rollback()
            print("dry run - rolled back, nothing written. Add --apply to write.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
