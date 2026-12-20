"""What's New announcements: reading the files and who sees which (app/core/announcements.py)."""
from datetime import date, timedelta

from app.core import announcements as ann


def _write(d, name, front, body="Line one.\n- a bullet"):
    (d / name).write_text(f"---\n{front}\n---\n{body}\n", encoding="utf-8")


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ann, "ANN_DIR", tmp_path)
    monkeypatch.setattr(ann, "_cache", {"stamp": None, "items": []})
    monkeypatch.setattr(ann, "today", lambda: date(2026, 12, 21))


def test_reads_files_and_defaults(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _write(tmp_path, "2026-12-21-product-table.md", "title: Product Table\ntype: major\nhighlight: product-table")
    (tmp_path / "README.md").write_text("not an announcement")
    items = ann.all_announcements()
    assert [a["key"] for a in items] == ["2026-12-21-product-table"]
    a = items[0]
    assert a["type"] == "major" and a["highlight"] == "product-table"
    assert a["until"] == (date(2026, 12, 21) + timedelta(days=ann.DEFAULT_DAYS)).isoformat()
    assert a["body"].startswith("Line one.")


def test_dates_window(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _write(tmp_path, "2026-12-25-future.md", "title: Later")
    _write(tmp_path, "2026-11-01-old.md", "title: Old\nuntil: 2026-12-01")
    _write(tmp_path, "2026-12-20-live.md", "title: Live")
    assert [a["key"] for a in ann.for_user("operator", "4S Logistics")] == ["2026-12-20-live"]


def test_audience(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _write(tmp_path, "2026-12-21-ops.md", "title: Ops\nroles: Operator, Tenant Admin")
    _write(tmp_path, "2026-12-21-fiveway.md", "title: 5WAY\ncustomers: 5WAY")
    _write(tmp_path, "2026-12-21-all.md", "title: All\nroles: everyone")
    keys = lambda role, tenant, see_all=False: sorted(a["key"].split("-")[-1] for a in ann.for_user(role, tenant, see_all))
    assert keys("operator", "4S Logistics") == ["all", "ops"]
    assert keys("tenant_admin", "5WAY Logistics") == ["all", "fiveway", "ops"]
    assert keys("manager", "5way logistics") == ["all", "fiveway"]
    assert keys("support", None) == ["all"]
    assert keys("super_admin", None, see_all=True) == ["all", "fiveway", "ops"]
