"""Copy the old Change & Defect Tracker (axioralabs.ai/qa, SQLite tracker.db + uploads/) into Tickets.

One-off, decided 19 Dec 2026: everything is copied (also Deployed items), so the whole history is in
one place. Run on a server after copying the tracker's data folder there:

    venv/bin/python -m app.core.old_tracker_import /path/to/data            # dry run: what would happen
    venv/bin/python -m app.core.old_tracker_import /path/to/data --apply    # copy

Mapping:
  category requirement / defect   -> kind (same)
  status new, assigned            -> Open
  status in_development .. qa_rejected -> In Progress
  status qa_approved, ready_for_production, deployed -> Fixed (fixed_at = deployed_at or last change)
  priority blocker .. low         -> same; product, module, due date -> same
  assigned_to / created_by        -> the Cargora login with the same email, else the name only
  description + defect / requirement fields -> details, headed "Old tracker: CD-0012"
  comments, self-tests, QA results, deployment -> comments with their original author and date
  attachments                     -> the ticket's files (copied into uploads/support_items)
Releases and deployments are not copied - Tickets has no releases.

Safe to run again: an item whose old key is already in Tickets (source "old_tracker") is skipped.
New RD numbers follow the current last one; the original raised date is kept.
"""
from __future__ import annotations

import mimetypes
import shutil
import sqlite3
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

SOURCE = "old_tracker"
STATUS = {
    "new": "open", "assigned": "open",
    "in_development": "in_progress", "self_test": "in_progress", "ready_for_qa": "in_progress",
    "qa_in_progress": "in_progress", "qa_rejected": "in_progress",
    "qa_approved": "fixed", "ready_for_production": "fixed", "deployed": "fixed",
}
OLD_LABEL = {
    "new": "New", "assigned": "Assigned", "in_development": "In Development", "self_test": "Self Test",
    "ready_for_qa": "Ready for QA", "qa_in_progress": "QA in progress", "qa_rejected": "QA Rejected",
    "qa_approved": "QA Approved", "ready_for_production": "Ready for Production", "deployed": "Deployed",
}
PRIORITIES = ("blocker", "critical", "high", "medium", "low")
SECTIONS = (
    ("steps_to_reproduce", "Steps to reproduce"), ("actual_behaviour", "What happened"),
    ("expected_behaviour", "Expected"), ("environment", "Where"),
    ("business_requirement", "Business requirement"), ("acceptance_criteria", "Acceptance criteria"),
    ("implementation_notes", "Implementation notes"),
)


def _when(s: str | None) -> datetime | None:
    """The tracker's ISO-8601 UTC text -> an aware datetime."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _day(s: str | None) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def _rows(con: sqlite3.Connection, sql: str, *args) -> list[dict]:
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:          # a table an older tracker did not have
        return []


def _details(it: dict) -> str:
    head = f"Old tracker: {it['item_key'] or 'CD-' + str(it['id'])}"
    if (it.get("requested_by") or "").strip():
        head += f" · Requested by {it['requested_by'].strip()}"
    parts = [head, (it.get("description") or "").strip()]
    for col, label in SECTIONS:
        v = (it.get(col) or "").strip()
        if v:
            parts.append(f"{label}:\n{v}")
    return "\n\n".join(p for p in parts if p)


def run(db: Session, data_dir: str | Path, apply: bool = False, files_dir: Path | None = None) -> dict:
    """Copy (apply=True) or only count (dry run). Returns a summary."""
    from app.models.support_item import SupportItem, SupportItemFile, SupportItemNote
    from app.models.user import User

    data = Path(data_dir)
    con = sqlite3.connect(f"file:{data / 'tracker.db'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    uploads = data / "uploads"
    if files_dir is None:
        from app.api.v1.support_items import _files_dir
        files_dir = _files_dir()

    people = {r["id"]: r for r in _rows(con, "SELECT id, name, email FROM users")}
    logins = {u.email.lower(): u for u in db.query(User).filter(User.is_active.is_(True)).all() if u.email}
    products = {r["id"]: r["name"] for r in _rows(con, "SELECT id, name FROM products")}

    def who(uid) -> tuple[str | None, str]:
        p = people.get(uid)
        if not p:
            return None, ""
        u = logins.get((p["email"] or "").lower())
        return (u.id, (u.full_name or u.email)) if u else (None, p["name"] or p["email"] or "")

    done = {n.split("\n", 1)[0].removeprefix("Old tracker: ").split(" ·", 1)[0]
            for (n,) in db.query(SupportItem.details).filter(SupportItem.source == SOURCE).all()}
    last = db.query(SupportItem).order_by(SupportItem.number.desc()).first()
    number = last.number if last else 0
    out = {"items": 0, "skipped": 0, "comments": 0, "files": 0, "missing_files": 0,
           "people_matched": sorted({who(i)[1] for i in people if who(i)[0]}),
           "people_not_matched": sorted({who(i)[1] for i in people if not who(i)[0]}),
           "by_status": {"open": 0, "in_progress": 0, "fixed": 0}}

    for it in _rows(con, "SELECT * FROM items ORDER BY id"):
        key = it["item_key"] or f"CD-{it['id']:04d}"
        if key in done:
            out["skipped"] += 1
            continue
        status = STATUS.get(it["status"], "open")
        out["items"] += 1
        out["by_status"][status] += 1
        notes: list[tuple[datetime | None, int | None, str]] = []
        for c in _rows(con, "SELECT user_id, body, created_at FROM comments WHERE item_id = ? ORDER BY id", it["id"]):
            notes.append((_when(c["created_at"]), c["user_id"], c["body"] or ""))
        for t in _rows(con, "SELECT result, cycle, notes, created_by, created_at FROM self_tests WHERE item_id = ? ORDER BY id", it["id"]):
            notes.append((_when(t["created_at"]), t["created_by"], f"Self-test {t['result']} (cycle {t['cycle']}): {t['notes'] or ''}".strip()))
        for q in _rows(con, "SELECT result, cycle, notes, observed, created_by, created_at FROM qa_verifications WHERE item_id = ? ORDER BY id", it["id"]):
            text = f"QA {q['result']} (cycle {q['cycle']}): {q['notes'] or ''}".strip()
            if (q.get("observed") or "").strip():
                text += f"\nObserved: {q['observed'].strip()}"
            notes.append((_when(q["created_at"]), q["created_by"], text))
        if it.get("deployed_at"):
            notes.append((_when(it["deployed_at"]), it.get("deployed_by"),
                          f"Deployed{(' in version ' + it['deployed_version']) if it.get('deployed_version') else ''}."))
        notes.sort(key=lambda n: n[0] or datetime.min.replace(tzinfo=timezone.utc))
        out["comments"] += len(notes)
        files = _rows(con, "SELECT original_name, stored_name, mime, size, uploaded_by, created_at FROM attachments WHERE item_id = ? ORDER BY id", it["id"])
        present = [f for f in files if (uploads / Path(f["stored_name"]).name).is_file()]
        out["files"] += len(present)
        out["missing_files"] += len(files) - len(present)
        if not apply:
            continue

        number += 1
        created = _when(it["created_at"]) or datetime.now(timezone.utc)
        raised_id, raised_name = who(it["created_by"])
        assigned_id, _ = who(it["assigned_to"])
        item = SupportItem(
            number=number, kind=it["category"] if it["category"] in ("requirement", "defect") else "defect",
            title=(it["title"] or key).strip()[:300], details=_details({**it, "item_key": key}),
            product=(products.get(it["product_id"]) or "Cargora")[:100], module=(it.get("module") or "").strip()[:100],
            priority=it["priority"] if it["priority"] in PRIORITIES else "medium", status=status,
            assigned_to_id=assigned_id, raised_by_id=raised_id, raised_by_name=raised_name[:255],
            due_date=_day(it.get("due_date")), source=SOURCE, original_text="",
            fixed_at=(_when(it.get("deployed_at")) or _when(it["updated_at"])) if status == "fixed" else None,
        )
        item.created_at = created
        item.updated_at = _when(it["updated_at"]) or created
        db.add(item)
        db.flush()
        n = SupportItemNote(item_id=item.id, kind="created", user_id=raised_id, user_name=raised_name[:255],
                            text=f"Copied from the old tracker ({key}). Its status there: {OLD_LABEL.get(it['status'], it['status'])}.")
        n.created_at = created
        db.add(n)
        for at, uid, text in notes:
            u_id, u_name = who(uid)
            n = SupportItemNote(item_id=item.id, kind="comment", text=text, user_id=u_id, user_name=u_name[:255])
            n.created_at = at or created
            db.add(n)
        for f in present:
            name = Path(f["original_name"] or f["stored_name"]).name[:200]
            dest = files_dir / f"{uuid.uuid4().hex}{Path(name).suffix[:10]}"
            shutil.copyfile(uploads / Path(f["stored_name"]).name, dest)
            u_id, u_name = who(f["uploaded_by"])
            sf = SupportItemFile(item_id=item.id, file_name=name, path=str(dest), user_id=u_id, user_name=u_name[:255],
                                 content_type=(f["mime"] or mimetypes.guess_type(name)[0] or "")[:100],
                                 size=int(f["size"] or dest.stat().st_size))
            sf.created_at = _when(f["created_at"]) or created
            db.add(sf)
        db.commit()
    con.close()
    return out


if __name__ == "__main__":
    import json

    from app.db.session import SessionLocal

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit("usage: python -m app.core.old_tracker_import /path/to/tracker-data [--apply]")
    with SessionLocal() as s:
        summary = run(s, args[0], apply="--apply" in sys.argv)
    print(("COPIED" if "--apply" in sys.argv else "DRY RUN - nothing written") + "\n" + json.dumps(summary, indent=2))
