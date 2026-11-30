"""Office printing P4: automatic printing - once per job, at the assigned user's moment, on their
printer; never the backlog; print hours; E-Docket failure still prints the documents."""
import uuid
from datetime import datetime, timedelta, timezone

import fitz
import pytest

from app.core import auto_print as ap
from app.core import printing as pr
from app.models.job import Job
from app.models.print_agent import PrintAgent, Printer, PrintJob, PrintProfile
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import make_tenant, make_user

NOW = datetime.now(timezone.utc)


def _pdf(pages=2) -> bytes:
    d = fitz.open()
    for i in range(pages):
        d.new_page().insert_text((72, 72), f"doc page {i + 1}")
    out = d.tobytes()
    d.close()
    return out


def _png() -> bytes:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 28), False)
    pix.set_rect(pix.irect, (255, 255, 0))
    return pix.tobytes("png")


@pytest.fixture(autouse=True)
def _stubs(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "print_dir", lambda: tmp_path)
    monkeypatch.setattr(ap, "documents_pdf", lambda db, job: (_pdf(2), 2))
    monkeypatch.setattr(ap, "render_edocket_png", lambda db, job: [_png(), _png()])


def _setup(db_session, when="ready_for_review", auto_on=True, enabled_ago=timedelta(hours=1)):
    t = make_tenant(db_session, name=f"A-{uuid.uuid4().hex[:5]}")
    t.print_allowed = True
    t.auto_print_enabled = auto_on
    t.auto_print_enabled_at = NOW - enabled_ago
    g = TemplateGroup(tenant_id=t.id, name="Air", status="approved", mode="Air Import",
                      docket_format="air_import")
    db_session.add(g)
    db_session.commit()
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    op = make_user(db_session, role="operator", tenant=t, email=f"op-{uuid.uuid4().hex[:5]}@x.com", full_name="Malar")
    agent = PrintAgent(tenant_id=t.id, name="PC")
    db_session.add(agent)
    db_session.flush()
    printer = Printer(tenant_id=t.id, agent_id=agent.id, name="1st floor", device="folder:///tmp/a")
    db_session.add(printer)
    db_session.flush()
    pr.save_profile(db_session, t.id, op.id, {"auto_print": True, "print_when": when, "printer_id": printer.id,
                                              "desk": "Row B"})
    db_session.commit()
    return t, g, op, printer


def _job(db_session, t, g, op=None, **kw):
    j = Job(tenant_id=t.id, group_id=g.id, reference=kw.pop("reference", f"JOB-{uuid.uuid4().hex[:6].upper()}"),
            status=kw.pop("status", "extracted"), assigned_operator_id=op.id if op else None, **kw)
    db_session.add(j)
    db_session.commit()
    return j


def _auto(db_session, job):
    return db_session.query(PrintJob).filter(PrintJob.job_id == job.id).all()


def test_ready_for_review_prints_once_with_edocket_and_cover(db_session):
    t, g, op, printer = _setup(db_session)
    job = _job(db_session, t, g, op, extraction_finished_at=NOW - timedelta(minutes=2))
    assert ap.sweep(db_session) == 1
    [pj] = _auto(db_session, job)
    assert pj.status == "queued" and pj.kind == "ready_for_review" and pj.printer_id == printer.id
    assert pj.pages == 1 + 2 + 2 and pj.error is None                 # cover + E-Docket 2 + documents 2
    with fitz.open(pj.file_path) as d:
        assert "MALAR" in d[0].get_text() and "Row B" in d[0].get_text()
    assert ap.sweep(db_session) == 0 and len(_auto(db_session, job)) == 1   # once per job
    # re-extracted later: still not printed again
    job.extraction_finished_at = NOW
    db_session.commit()
    ap.sweep(db_session)
    assert len(_auto(db_session, job)) == 1


def test_backlog_is_never_printed(db_session):
    t, g, op, _p = _setup(db_session, enabled_ago=timedelta(minutes=5))
    old = _job(db_session, t, g, op, extraction_finished_at=NOW - timedelta(hours=2))
    ap.sweep(db_session)
    assert _auto(db_session, old) == []


def test_after_erp_waits_for_a_successful_entry(db_session):
    t, g, op, _p = _setup(db_session, when="after_erp")
    job = _job(db_session, t, g, op, extraction_finished_at=NOW - timedelta(minutes=3))
    ap.sweep(db_session)
    assert _auto(db_session, job) == []                               # ready, but this user prints after ERP
    job.gk2_status, job.status = "failed", "failed"                     # ERP failed: nothing
    db_session.commit()
    ap.sweep(db_session)
    assert _auto(db_session, job) == []
    job.status, job.gk2_status, job.completed_at = "completed", "submitted", NOW   # retry succeeded
    db_session.commit()
    ap.sweep(db_session)
    [pj] = _auto(db_session, job)
    assert pj.kind == "after_erp" and pj.status == "queued"
    job.completed_at = NOW + timedelta(minutes=5)                       # re-entered after a correction
    db_session.commit()
    ap.sweep(db_session)
    assert len(_auto(db_session, job)) == 1


def test_unassigned_job_uses_the_unassigned_row(db_session):
    t, g, _op, printer = _setup(db_session)
    loose = _job(db_session, t, g, None, extraction_finished_at=NOW)
    ap.sweep(db_session)
    assert _auto(db_session, loose) == []                              # Unassigned row not set up yet
    other = _job(db_session, t, g, None, extraction_finished_at=NOW)
    pr.save_profile(db_session, t.id, None, {"auto_print": True, "printer_id": printer.id, "desk": "Team lead"})
    db_session.commit()
    ap.sweep(db_session)
    [pj] = _auto(db_session, other)
    assert "Unassigned" in pj.title
    with fitz.open(pj.file_path) as d:
        assert "UNASSIGNED" in d[0].get_text()


def test_edocket_failure_still_prints_the_documents(db_session, monkeypatch):
    def boom(db, job):
        raise RuntimeError("browser not installed")
    monkeypatch.setattr(ap, "render_edocket_png", boom)
    t, g, op, _p = _setup(db_session)
    job = _job(db_session, t, g, op, extraction_finished_at=NOW)
    ap.sweep(db_session)
    [pj] = _auto(db_session, job)
    assert pj.status == "queued" and pj.pages == 1 + 2 and "E-Docket could not be drawn" in pj.error


def test_print_hours_hold_the_print(db_session):
    t, g, op, _p = _setup(db_session)
    pp = db_session.query(PrintProfile).filter(PrintProfile.user_id == op.id).one()
    local = NOW.astimezone(ap.IST)
    start = (local + timedelta(hours=2)).strftime("%H:%M")
    end = (local + timedelta(hours=3)).strftime("%H:%M")
    pp.hours_from, pp.hours_to = start, end
    db_session.commit()
    job = _job(db_session, t, g, op, extraction_finished_at=NOW)
    ap.sweep(db_session)
    [pj] = _auto(db_session, job)
    assert pj.not_before is not None and pr._aware(pj.not_before) > NOW
    assert pr._aware(pj.expires_at) - pr._aware(pj.not_before) == ap.EXPIRE_AFTER


def test_not_before_for_windows():
    pp = PrintProfile(hours_from="09:00", hours_to="18:00")
    at = lambda h, m=0: datetime(2026, 11, 29, h, m, tzinfo=ap.IST).astimezone(timezone.utc)
    assert ap.not_before_for(pp, at(10)) is None
    assert ap.not_before_for(pp, at(20)).astimezone(ap.IST).hour == 9            # next morning
    assert ap.not_before_for(pp, at(7)).astimezone(ap.IST).day == 29
    night = PrintProfile(hours_from="22:00", hours_to="06:00")
    assert ap.not_before_for(night, at(23)) is None and ap.not_before_for(night, at(3)) is None
    assert ap.not_before_for(night, at(12)).astimezone(ap.IST).hour == 22
    assert ap.not_before_for(PrintProfile(hours_from="", hours_to=""), at(3)) is None


def test_switched_off_prints_nothing(db_session):
    t, g, op, _p = _setup(db_session, auto_on=False)
    job = _job(db_session, t, g, op, extraction_finished_at=NOW)
    ap.sweep(db_session)
    assert _auto(db_session, job) == []


def test_documents_pdf_uses_template_order_and_page_images(db_session, tmp_path, monkeypatch):
    """The real document builder: classified documents in template order, every page image."""
    from app.api.v1 import jobs as jobs_mod
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    monkeypatch.undo()                                       # the real documents_pdf, not the stub
    monkeypatch.setattr(jobs_mod, "_job_doc_dir", lambda jid: tmp_path / jid)
    t, g, op, _p = _setup(db_session)
    bl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Bill of Lading", doc_type="bl", order_index=0)
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="invoice", order_index=1)
    db_session.add_all([bl, inv])
    db_session.commit()
    job = _job(db_session, t, g, op)
    docs = []
    for tdoc, pages in ((inv, 1), (bl, 2)):                  # added out of order on purpose
        jd = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=tdoc.id, file_path="x.pdf", page_count=pages, file_index=0)
        db_session.add(jd)
        db_session.flush()
        (tmp_path / jd.id / "pages").mkdir(parents=True)
        for n in range(1, pages + 1):
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 150 + (100 if tdoc is bl else 0), 210), False)
            pix.save(str(tmp_path / jd.id / "pages" / f"page_{n}.png"))
        docs.append(jd)
    unplaced = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, file_path=None, page_count=3, file_index=1)
    db_session.add(unplaced)
    db_session.commit()
    pdf, n = ap.documents_pdf(db_session, job)
    assert n == 3                                            # BL 2 + Invoice 1; the empty slot skipped
    with fitz.open(stream=pdf, filetype="pdf") as d:
        widths = [round(p.rect.width) for p in d]
    assert widths[0] > widths[2]                             # BL pages (wider test images) come first



def test_a_template_with_no_docket_prints_the_documents_only(db_session, monkeypatch):
    """TemplateGroup.docket_format None (the default since 30 Nov 2026): no docket is drawn and
    the print carries no "could not be drawn" note - cover + documents only."""
    calls = []
    monkeypatch.setattr(ap, "render_edocket_png", lambda db, job: calls.append(job.id) or [])
    t, g, op, _p = _setup(db_session)
    g.docket_format = None
    db_session.commit()
    job = _job(db_session, t, g, op, extraction_finished_at=NOW)
    ap.sweep(db_session)
    [pj] = _auto(db_session, job)
    assert calls == [] and pj.pages == 1 + 2 and pj.error is None
