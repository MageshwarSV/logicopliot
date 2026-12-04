"""E-Docket choices are saved on the job and read back (Print pages prints the same docket)."""
from types import SimpleNamespace

from app.api.v1 import edocket
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR
from tests.conftest import make_tenant, make_user


def test_save_and_read_back(db_session, monkeypatch):
    tenant = make_tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="Sea", status="approved")
    db_session.add(g)
    db_session.commit()
    job = Job(tenant_id=tenant.id, group_id=g.id, reference="JOB-ED", status="extracted")
    db_session.add(job)
    db_session.commit()
    op = make_user(db_session, role=OPERATOR, tenant=tenant, email="op-ed@example.com", full_name="Nivetha")
    monkeypatch.setattr("app.api.v1.jobs._load_job", lambda db, jid, scope, user=None: db.get(Job, jid))
    assert edocket.get_edocket(job.id, db_session, None, op)["state"] is None
    state = {"transactionMode": "Transaction", "fclLcl": "LCL", "categories": ["HOME CONSUMPTION"],
             "values": {"Weight (Gross)": "2041.000 KG"}}
    saved = edocket.save_edocket(job.id, edocket.EDocketState(state=state), db_session, None, op)
    assert saved["saved_by"] == "Nivetha"
    assert edocket.get_edocket(job.id, db_session, None, op)["state"] == state


# --------------------------------------------------------------------------------------- #
# GATE - I's "Prepared By Mr./Mrs. (Email)" - who sent the mail this job was made from.     #
# --------------------------------------------------------------------------------------- #

def _job_with_group(db_session, tenant, reference):
    g = TemplateGroup(tenant_id=tenant.id, name="Sea " + reference, status="approved")
    db_session.add(g)
    db_session.commit()
    job = Job(tenant_id=tenant.id, group_id=g.id, reference=reference, status="extracted")
    db_session.add(job)
    db_session.commit()
    return job


def test_source_email_comes_from_the_mail_the_job_was_made_from(db_session):
    from app.models.email_seen import EmailSeen

    tenant = make_tenant(db_session)
    job = _job_with_group(db_session, tenant, "JOB-GATE1")
    db_session.add(EmailSeen(message_id="<a@mail>", sender="airimport@4slogistics.com",
                             verdict="matched", job_id=job.id))
    db_session.commit()
    assert edocket._source_email(db_session, job.id) == "airimport@4slogistics.com"


def test_source_email_falls_back_to_the_pending_tray(db_session):
    """A mail an operator pointed at a job by hand has no email_seen row of its own."""
    from app.models.pending_email import PendingEmail

    tenant = make_tenant(db_session)
    job = _job_with_group(db_session, tenant, "JOB-GATE2")
    db_session.add(PendingEmail(message_id="<b@mail>", sender="seaimport@4slogistics.com",
                                status="resolved", resolved_job_id=job.id))
    db_session.commit()
    assert edocket._source_email(db_session, job.id) == "seaimport@4slogistics.com"


def test_an_uploaded_job_has_no_sender(db_session):
    """GATE - I's email box stays empty rather than guessing a name onto a signed checklist."""
    tenant = make_tenant(db_session)
    job = _job_with_group(db_session, tenant, "JOB-GATE3")
    assert edocket._source_email(db_session, job.id) is None


def test_get_edocket_carries_the_sender_without_storing_it(db_session, monkeypatch):
    """source_email is read live, so it is never part of what the operator saved."""
    from app.models.email_seen import EmailSeen

    tenant = make_tenant(db_session)
    job = _job_with_group(db_session, tenant, "JOB-GATE4")
    db_session.add(EmailSeen(message_id="<c@mail>", sender="exports@4slogistics.com",
                             verdict="matched", job_id=job.id))
    db_session.commit()
    op = make_user(db_session, role=OPERATOR, tenant=tenant, email="op-gate@example.com",
                   full_name="Nivetha")
    monkeypatch.setattr("app.api.v1.jobs._load_job", lambda db, jid, scope, user=None: db.get(Job, jid))

    assert edocket.get_edocket(job.id, db_session, None, op)["source_email"] == "exports@4slogistics.com"

    gate = {"gate1_email": "someone.else@example.com", "gate2_received_date": "05/12/2026"}
    edocket.save_edocket(job.id, edocket.EDocketState(state={"gate": gate}), db_session, None, op)
    again = edocket.get_edocket(job.id, db_session, None, op)
    # What the operator typed is kept as typed; the live sender rides alongside it, not inside.
    assert again["state"]["gate"] == gate
    assert again["source_email"] == "exports@4slogistics.com"
