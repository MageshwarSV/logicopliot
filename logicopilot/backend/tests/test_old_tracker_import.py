"""Copying the old tracker (tracker.db + uploads/) into Tickets - app/core/old_tracker_import.py."""
import sqlite3
from pathlib import Path

from app.core.old_tracker_import import run
from app.models.support_item import SupportItem, SupportItemFile, SupportItemNote
from app.models.user import DEVELOPER
from tests.conftest import make_user

SCHEMA = Path(__file__).parent / "fixtures" / "old_tracker_schema.sql"
T = "2026-11-02T10:00:00.000Z"


def _tracker(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "uploads").mkdir(parents=True)
    con = sqlite3.connect(data / "tracker.db")
    con.execute("PRAGMA foreign_keys = OFF")
    con.executescript(SCHEMA.read_text())
    con.executescript(f"""
      INSERT INTO users (id, name, email, password_hash, role, created_at, updated_at) VALUES
        (1, 'Divya D', 'Divya.Dharshni@axioralabs.ai', 'x', 'developer', '{T}', '{T}'),
        (2, 'Old Tester', 'tester@gmail.com', 'x', 'qa', '{T}', '{T}');
      INSERT INTO products (id, name, created_at) VALUES (1, 'Cargora', '{T}');
      INSERT INTO items (id, item_key, category, title, description, product_id, module, priority, requested_by,
                         assigned_to, status, steps_to_reproduce, created_by, created_at, updated_at, deployed_at, deployed_version)
        VALUES (1, 'CD-0001', 'defect', 'BL number missing in ERP', 'BL not copied', 1, 'ERP entry', 'blocker', 'Mageshwar',
                1, 'deployed', '1. Open JOB-1', 2, '{T}', '2026-11-05T10:00:00.000Z', '2026-11-05T09:00:00.000Z', 'v2.3'),
               (2, 'CD-0002', 'requirement', 'Add Tamil voice', 'Voice in Tamil', 1, NULL, 'medium', 'Senthil',
                NULL, 'qa_rejected', NULL, 1, '{T}', '{T}', NULL, NULL),
               (3, 'CD-0003', 'defect', 'Typo on login', 'Spelling', 1, NULL, 'low', 'Ashraf',
                NULL, 'new', NULL, 2, '{T}', '{T}', NULL, NULL);
      INSERT INTO comments (item_id, user_id, body, created_at) VALUES (1, 2, 'Seen again today', '2026-11-03T10:00:00.000Z');
      INSERT INTO qa_verifications (item_id, cycle, result, tested_on, notes, observed, created_by, created_at)
        VALUES (2, 1, 'rejected', '2026-11-04', 'Hindi comes out', 'Devanagari text', 2, '2026-11-04T10:00:00.000Z');
      INSERT INTO attachments (item_id, context, original_name, stored_name, mime, size, uploaded_by, created_at) VALUES
        (1, 'item', 'screen.png', 'abc123.png', 'image/png', 4, 2, '{T}'),
        (1, 'item', 'gone.png', 'missing.png', 'image/png', 4, 2, '{T}');
    """)
    con.commit()
    con.close()
    (data / "uploads" / "abc123.png").write_bytes(b"\x89PNG")
    return data


def test_dry_run_then_copy_then_again(db_session, tmp_path):
    data = _tracker(tmp_path)
    divya = make_user(db_session, role=DEVELOPER, email="divya.dharshni@axioralabs.ai", full_name="Divya")
    files = tmp_path / "files"
    files.mkdir()

    dry = run(db_session, data, apply=False, files_dir=files)
    assert dry["items"] == 3 and dry["by_status"] == {"open": 1, "in_progress": 1, "fixed": 1}
    assert dry["files"] == 1 and dry["missing_files"] == 1 and dry["people_not_matched"] == ["Old Tester"]
    assert db_session.query(SupportItem).count() == 0                                   # nothing written

    out = run(db_session, data, apply=True, files_dir=files)
    assert out["items"] == 3
    one = db_session.query(SupportItem).filter(SupportItem.title == "BL number missing in ERP").one()
    assert one.number == 1 and one.status == "fixed" and one.priority == "blocker" and one.module == "ERP entry"
    assert one.assigned_to_id == divya.id and one.raised_by_name == "Old Tester" and one.raised_by_id is None
    assert one.details.startswith("Old tracker: CD-0001 · Requested by Mageshwar") and "Steps to reproduce:\n1. Open JOB-1" in one.details
    assert one.created_at.year == 2026 and one.created_at.month == 11 and one.fixed_at is not None
    texts = [n.text for n in db_session.query(SupportItemNote).filter(SupportItemNote.item_id == one.id).order_by(SupportItemNote.created_at)]
    assert texts[0].startswith("Copied from the old tracker (CD-0001). Its status there: Deployed")
    assert "Seen again today" in texts and "Deployed in version v2.3." in texts
    f = db_session.query(SupportItemFile).filter(SupportItemFile.item_id == one.id).one()
    assert f.file_name == "screen.png" and Path(f.path).read_bytes() == b"\x89PNG"

    two = db_session.query(SupportItem).filter(SupportItem.title == "Add Tamil voice").one()
    assert two.kind == "requirement" and two.status == "in_progress" and two.raised_by_id == divya.id
    qa = db_session.query(SupportItemNote).filter(SupportItemNote.item_id == two.id, SupportItemNote.kind == "comment").one()
    assert qa.text.startswith("QA rejected (cycle 1): Hindi comes out") and "Observed: Devanagari text" in qa.text

    again = run(db_session, data, apply=True, files_dir=files)                         # safe to run again
    assert again["items"] == 0 and again["skipped"] == 3 and db_session.query(SupportItem).count() == 3
