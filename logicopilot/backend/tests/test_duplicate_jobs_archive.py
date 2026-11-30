"""Duplicate Jobs (renamed from Duplicate Emails, 2026-11-30): Archive and Process Anyway.

Archive takes a held pre-alert off the list but KEEPS the mail, so the Archived view can still
Process Anyway it if it turns out to be a separate shipment after all. Same access gate as
every other action here (_visible_duplicates).
"""
from pathlib import Path

from tests.conftest import login
from tests.test_duplicate_email_scoping import _job, _operator, _two_modes


def _bls(resp):
    assert resp.status_code == 200, resp.text
    return {r["bl_number"] for r in resp.json()}


def test_archive_moves_it_to_the_archived_view_and_keeps_the_mail(client, db_session, tmp_path):
    tenant, sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    raw = tmp_path / "original.eml"
    raw.write_bytes(b"Subject: x\r\n\r\nbody")
    sea_dup.raw_path = str(raw)
    db_session.commit()
    op = _operator(db_session, tenant, email="sea@example.com", modes=["Sea Import"])
    login(client, op.email)

    resp = client.post(f"/api/v1/duplicate-emails/{sea_dup.id}/archive")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "archived"
    assert resp.json()["can_process"] is True
    assert Path(raw).exists()

    assert _bls(client.get("/api/v1/duplicate-emails")) == set()
    assert _bls(client.get("/api/v1/duplicate-emails?view=archived")) == {"1078279555"}


def test_an_old_deleted_row_shows_under_archived_without_process(client, db_session):
    tenant, _sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    sea_dup.status = "deleted"
    db_session.commit()
    op = _operator(db_session, tenant, email="sea@example.com", modes=["Sea Import"])
    login(client, op.email)

    rows = client.get("/api/v1/duplicate-emails?view=archived").json()
    assert [r["bl_number"] for r in rows] == ["1078279555"]
    assert rows[0]["can_process"] is False


def test_archive_is_held_to_the_same_access_gate(client, db_session):
    tenant, _sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    air_op = _operator(db_session, tenant, email="air@example.com", modes=["Air Import"])
    login(client, air_op.email)

    assert client.post(f"/api/v1/duplicate-emails/{sea_dup.id}/archive").status_code == 404
    db_session.refresh(sea_dup)
    assert sea_dup.status == "pending"


def test_an_archived_one_can_still_be_processed(client, db_session):
    """Process Anyway from Archived reaches the same checks as from the list - here the kept
    mail is missing, so the honest answer is 409, not 404."""
    tenant, _sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    sea_dup.status = "archived"
    db_session.commit()
    op = _operator(db_session, tenant, email="sea@example.com", modes=["Sea Import"])
    login(client, op.email)

    assert client.post(f"/api/v1/duplicate-emails/{sea_dup.id}/process").status_code == 409


def test_an_archived_one_cannot_be_archived_again(client, db_session):
    tenant, _sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    sea_dup.status = "archived"
    db_session.commit()
    op = _operator(db_session, tenant, email="sea@example.com", modes=["Sea Import"])
    login(client, op.email)

    assert client.post(f"/api/v1/duplicate-emails/{sea_dup.id}/archive").status_code == 404


def test_the_list_carries_the_matched_jobs_assignee(client, db_session):
    tenant, sea, _air, sea_dup, _air_dup = _two_modes(db_session)
    op = _operator(db_session, tenant, email="sea@example.com", modes=["Sea Import"])
    original = _job(db_session, tenant, sea, reference="JOB-SEA-1", assigned_operator_id=op.id)
    sea_dup.original_job_id = original.id
    sea_dup.original_reference = original.reference
    db_session.commit()
    login(client, op.email)

    row = client.get("/api/v1/duplicate-emails").json()[0]
    assert row["original_reference"] == "JOB-SEA-1"
    assert row["assigned_to"] == op.full_name
