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


# ---- one mail sent more than once: a decision on one copy is a decision on all ----------------
# Found live 2026-11-30, HAWB 4489294450: the sender's mail client sent one forward three times
# within a second, each with its own Message-ID. The first became the job, the other two were held
# here. Process Anyway on one made the new job; its twin stayed on the list as if untouched.

def _copies(db_session, tmp_path):
    from app.models.duplicate_email import DuplicateEmail
    from tests.test_duplicate_email_scoping import _duplicate, _group, _tenant

    tenant = _tenant(db_session)
    air = _group(db_session, tenant, name="Air import (November 5)", mode="Air Import")
    subject = "Fwd:\xa0FW: Pre-Alert | HAWB - 4489294450 | Christie Digital Systems"
    rows = []
    for mid, subj in (("<a@4s>", subject), ("<b@4s>", subject.replace("\xa0", " ")),
                      ("<c@4s>", "Revised invoice | HAWB - 4489294450")):
        row = _duplicate(db_session, tenant, air, bl="4489294450", message_id=mid)
        row.subject, row.sender = subj, "jose@4slogistics.com"
        raw = tmp_path / mid.strip("<>@") / "original.eml"
        raw.parent.mkdir()
        raw.write_bytes(b"Subject: x\r\n\r\nbody")
        row.raw_path = str(raw)
        rows.append(row)
    rows[1].sender = "Jose@4slogistics.com"   # the same sender, spelt with a capital
    db_session.commit()
    op = _operator(db_session, tenant, email="air@example.com", modes=["Air Import"])
    return tenant, air, op, rows, DuplicateEmail


def test_process_anyway_closes_the_other_copy_of_the_same_mail(client, db_session, tmp_path,
                                                               monkeypatch):
    import app.core.email_puller as puller

    tenant, air, op, (first, twin, revised), _ = _copies(db_session, tmp_path)
    new_job = _job(db_session, tenant, air, reference="JOB-404B73")
    monkeypatch.setattr(puller, "_mailbox_setup", lambda db, tid, gid: (object(), None))
    monkeypatch.setattr(puller, "_process_one_message",
                        lambda *a, **k: {"job_id": new_job.id})
    login(client, op.email)

    resp = client.post(f"/api/v1/duplicate-emails/{first.id}/process")
    assert resp.status_code == 200, resp.text

    for row in (first, twin, revised):
        db_session.refresh(row)
    assert (first.status, twin.status) == ("processed", "processed")
    assert twin.processed_job_id == new_job.id
    assert twin.raw_path is None and not (tmp_path / "b4s").exists()
    # A different mail about the same HAWB still waits for its own decision.
    assert revised.status == "pending" and Path(revised.raw_path).exists()
    pending = client.get("/api/v1/duplicate-emails").json()
    assert [r["subject"] for r in pending] == ["Revised invoice | HAWB - 4489294450"]


def test_archive_takes_the_other_copy_of_the_same_mail_with_it(client, db_session, tmp_path):
    _tenant, _air, op, (first, twin, revised), _ = _copies(db_session, tmp_path)
    login(client, op.email)

    assert client.post(f"/api/v1/duplicate-emails/{first.id}/archive").status_code == 200

    for row in (first, twin, revised):
        db_session.refresh(row)
    assert (first.status, twin.status, revised.status) == ("archived", "archived", "pending")
    # Archive keeps the mail, so Process Anyway still works on either copy from Archived.
    assert Path(twin.raw_path).exists()
    archived = client.get("/api/v1/duplicate-emails?view=archived").json()
    assert sorted(r["id"] for r in archived) == sorted([first.id, twin.id])


def test_process_anyway_from_archived_also_closes_the_archived_copy(client, db_session, tmp_path,
                                                                     monkeypatch):
    import app.core.email_puller as puller

    tenant, air, op, (first, twin, _revised), _ = _copies(db_session, tmp_path)
    first.status = twin.status = "archived"
    db_session.commit()
    new_job = _job(db_session, tenant, air, reference="JOB-NEW")
    monkeypatch.setattr(puller, "_mailbox_setup", lambda db, tid, gid: (object(), None))
    monkeypatch.setattr(puller, "_process_one_message",
                        lambda *a, **k: {"job_id": new_job.id})
    login(client, op.email)

    assert client.post(f"/api/v1/duplicate-emails/{twin.id}/process").status_code == 200
    db_session.refresh(first)
    assert first.status == "processed" and first.processed_job_id == new_job.id
    assert client.get("/api/v1/duplicate-emails?view=archived").json() == []


def test_another_customers_copy_is_never_touched(client, db_session, tmp_path):
    from tests.test_duplicate_email_scoping import _duplicate, _group, _tenant

    _t, _air, op, (first, _twin, _revised), _ = _copies(db_session, tmp_path)
    other_tenant = _tenant(db_session, name="Other Tenant")
    other_group = _group(db_session, other_tenant, name="Air", mode="Air Import")
    theirs = _duplicate(db_session, other_tenant, other_group, bl="4489294450", message_id="<o@x>")
    theirs.subject, theirs.sender = first.subject, first.sender
    db_session.commit()
    login(client, op.email)

    assert client.post(f"/api/v1/duplicate-emails/{first.id}/archive").status_code == 200
    db_session.refresh(theirs)
    assert theirs.status == "pending"
