"""Fix screen: Apply saves through the template update and keeps history, Revert restores,
AI Suggestion never saves, Test re-reads without touching jobs, lookups cannot be fixed."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import prompt_fix
from app.models.custom_field import CustomField
from app.models.field_mark import FieldMark
from app.models.prompt_change import PromptChange
from app.models.user import SUPER_ADMIN
from tests.conftest import make_tenant, make_user
from tests.test_extraction_corrections import _edit, _setup


def _field(db):
    tenant = make_tenant(db)
    group, tdoc, fvs = _setup(db, tenant, n_jobs=3)
    mark = db.query(FieldMark).filter(FieldMark.document_id == tdoc.id).one()
    mark.extraction_prompt, mark.value_format_hint = "Return the HAWB number.", "Numeric string"
    db.commit()
    for i, fv in enumerate(fvs):
        _edit(db, fv, f"9AN567{i}")
    return tenant, group, tdoc, mark, fvs


def test_info_apply_and_revert(db_session):
    tenant, group, tdoc, mark, _ = _field(db_session)
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-fix1@example.com", full_name="Senthil")
    i = prompt_fix.info(db_session, group.id, tdoc.id, "HBL No")
    assert i["editable"] and i["prompt"] == "Return the HAWB number." and i["format_hint"] == "Numeric string"

    prompt_fix.apply(db_session, group.id, tdoc.id, "HBL No", "Return the HAWB exactly as printed.",
                     "Letters and digits", sa)
    db_session.refresh(mark)
    assert mark.extraction_prompt == "Return the HAWB exactly as printed."
    assert mark.value_format_hint == "Letters and digits"
    change = db_session.query(PromptChange).one()
    assert (change.old_prompt, change.new_prompt, change.changed_by_name) == (
        "Return the HAWB number.", "Return the HAWB exactly as printed.", "Senthil")

    prompt_fix.revert(db_session, change.id, group.id, tdoc.id, "HBL No", sa)
    db_session.refresh(mark)
    assert mark.extraction_prompt == "Return the HAWB number." and mark.value_format_hint == "Numeric string"
    assert [c.action for c in db_session.query(PromptChange).order_by(PromptChange.created_at)] == ["apply", "revert"]


def test_unchanged_or_empty_prompt_is_refused(db_session):
    _t, group, tdoc, _m, _ = _field(db_session)
    with pytest.raises(HTTPException):
        prompt_fix.apply(db_session, group.id, tdoc.id, "HBL No", "Return the HAWB number.", "Numeric string", None)
    with pytest.raises(HTTPException):
        prompt_fix.apply(db_session, group.id, tdoc.id, "HBL No", "  ", None, None)


def test_lookup_field_cannot_be_fixed(db_session):
    tenant = make_tenant(db_session)
    group, _tdoc, _ = _setup(db_session, tenant, n_jobs=1)
    db_session.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name="ContainerTypeCode", kind="lookup"))
    db_session.commit()
    i = prompt_fix.info(db_session, group.id, None, "ContainerTypeCode")
    assert i["editable"] is False and "reference" in i["reason"]


def test_suggestion_is_shown_never_saved(db_session, monkeypatch):
    _t, group, tdoc, mark, _ = _field(db_session)
    sent = {}

    def fake(**kw):
        sent.update(kw)
        content = '{"analysis": "Letters were dropped.", "prompt": "Keep every letter.", "format_hint": "Alphanumeric"}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    monkeypatch.setattr("app.core.llm.create_chat_completion_with_retry", fake)
    monkeypatch.setattr(prompt_fix, "extraction_model", lambda db: ("gpt-4o-mini", False))
    out = prompt_fix.suggest(db_session, group.id, tdoc.id, "HBL No")
    assert out["prompt"] == "Keep every letter." and out["format_hint"] == "Alphanumeric"
    assert sent["model"] == "gpt-4o-mini"
    user_text = sent["messages"][1]["content"]
    assert "95670" in user_text and "9AN5670" in user_text          # the before/after pairs went
    db_session.refresh(mark)
    assert mark.extraction_prompt == "Return the HAWB number."      # nothing saved


def test_test_rereads_and_compares_without_changing_jobs(db_session, session_factory, monkeypatch):
    _t, group, tdoc, mark, fvs = _field(db_session)
    monkeypatch.setattr(prompt_fix, "TEST_WORKERS", 1)     # one SQLite connection in tests
    monkeypatch.setattr(prompt_fix, "_doc_text", lambda jd: "HAWB 9AN5670")
    monkeypatch.setattr(prompt_fix, "extraction_model", lambda db: ("gpt-4o-mini", False))
    monkeypatch.setattr("app.core.extraction.extract_document_fields",
                        lambda text, specs, tenant_id=None: {"HBL No": "9AN5670"})
    out = prompt_fix.test(session_factory, group.id, tdoc.id, "HBL No", "Keep every letter.", None)
    assert out["total"] == 3 and out["old_correct"] == 0 and out["new_correct"] == 1
    for fv in fvs:
        db_session.refresh(fv)
    assert [fv.corrected_value for fv in fvs] == ["9AN5670", "9AN5671", "9AN5672"]


def test_same_value_is_strict():
    assert prompt_fix.same_value("9an 5670", "9AN5670")
    assert prompt_fix.same_value("1,450.00", "1450")
    assert not prompt_fix.same_value("95670", "9AN5670")
    assert prompt_fix.same_value("", None)


def test_same_value_reads_a_date_written_another_way_as_the_same_day():
    assert prompt_fix.same_value("10-Dec-2026", "10/12/2026")          # JOB-9BF7F8
    assert prompt_fix.same_value("04-Dec-2026", "2026-12-04")
    assert not prompt_fix.same_value("10-Dec-2026", "12/10/2026")      # day first: 12 Oct
    assert not prompt_fix.same_value("10-Dec-2026", "11-Dec-2026")


def test_doc_text_uses_the_text_extraction_saved_before_page_ocr(monkeypatch):
    def no_ocr(*a, **k):
        raise AssertionError("page OCR read although extraction saved the text")

    monkeypatch.setattr("app.core.docai.get_page_ocr", no_ocr)
    jd = SimpleNamespace(id="d1", page_count=2, source_kind="pdf",
                         extracted_json={"text": "CC Charges in Dest. Currency 04-Dec-26 | Executed on (date)"})
    assert "04-Dec-26" in prompt_fix._doc_text(jd)


def test_computed_field_with_no_text_is_read_from_page_images(monkeypatch, tmp_path):
    """The heading line "=== name ===" is not text: with nothing else the pages go as images
    (production MAWB Date: scanned waybills, OCR off, Test answered blank 4 times)."""
    monkeypatch.setattr(prompt_fix, "_doc_dir", lambda i: tmp_path / i)
    (tmp_path / "d1" / "pages").mkdir(parents=True)
    (tmp_path / "d1" / "pages" / "page_1.png").write_bytes(b"png")
    monkeypatch.setattr(prompt_fix, "_doc_text", lambda jd: "")
    sent = {}

    def fake(prompt, text, **kw):
        sent.update(kw, text=text)
        return "04-Dec-2026"

    monkeypatch.setattr("app.core.llm.compute_custom_field", fake)
    jd = SimpleNamespace(id="d1", page_count=1, source_kind="pdf", original_name="awb.pdf")
    cf = SimpleNamespace(label_name="MAWB Date")
    out = prompt_fix._read_custom(None, cf, "Return the date.", [jd], None)
    assert out == {None: "04-Dec-2026"}
    assert [p.name for p in sent["images"]] == ["page_1.png"]


def _right_job(db, tenant, group, tdoc, mark, ref, value, erp="ok", auto=False, importer=""):
    from app.models.job import Job, JobDocument, JobFieldValue

    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="completed",
              erp_status=erp, auto_erp_submitted=auto)
    db.add(job)
    db.commit()
    jd = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=tdoc.id, file_path="fake.pdf", page_count=1)
    db.add(jd)
    db.commit()
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, mark_id=mark.id, job_document_id=jd.id,
                         template_document_id=tdoc.id, label_name="HBL No", extracted_value=value))
    if importer:
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Consignee", extracted_value=importer))
    db.commit()
    return job


def test_test_also_rereads_jobs_that_were_already_right_and_counts_what_the_new_prompt_breaks(
        db_session, session_factory, monkeypatch):
    from app.models.erp_learning import ErpCorrection

    tenant, group, tdoc, mark, fvs = _field(db_session)
    db = db_session
    _right_job(db, tenant, group, tdoc, mark, "JOB-R1", "1111", importer="NOKIA SOLUTIONS")
    _right_job(db, tenant, group, tdoc, mark, "JOB-R2", "2222", auto=True)              # auto, final unknown: not confirmed
    _right_job(db, tenant, group, tdoc, mark, "JOB-R7", "", auto=True)                  # auto, unknown and blank: left out
    r3 = _right_job(db, tenant, group, tdoc, mark, "JOB-R3", "3333", auto=True, importer="JUNIPER")
    r4 = _right_job(db, tenant, group, tdoc, mark, "JOB-R4", "4444")                    # team changed it in the ERP
    _right_job(db, tenant, group, tdoc, mark, "JOB-R5", "5555", erp="failed")           # never reached the ERP
    _right_job(db, tenant, group, tdoc, mark, "JOB-R6", "", importer="TEREX")           # rightly blank
    db.add(ErpCorrection(tenant_id=tenant.id, job_id=r3.id, job_field="Invoice No", sent_value="a", final_value="b"))
    db.add(ErpCorrection(tenant_id=tenant.id, job_id=r4.id, job_field="HBL No", sent_value="4444", final_value="4445",
                         nature="business"))
    db.commit()

    monkeypatch.setattr(prompt_fix, "TEST_WORKERS", 1)
    monkeypatch.setattr(prompt_fix, "_doc_text", lambda jd: "x")
    monkeypatch.setattr(prompt_fix, "extraction_model", lambda db: ("gpt-4o-mini", False))
    monkeypatch.setattr("app.core.extraction.extract_document_fields",
                        lambda text, specs, tenant_id=None: {"HBL No": "1111"})   # the new prompt reads 1111 everywhere
    out = prompt_fix.test(session_factory, group.id, tdoc.id, "HBL No", "Keep every letter.", None)

    right = {line["job_reference"]: line for line in out["lines"] if line["group"] == "right"}
    assert set(right) == {"JOB-R1", "JOB-R2", "JOB-R3", "JOB-R6"}
    assert right["JOB-R1"]["new_matches"] and not right["JOB-R3"]["new_matches"] and not right["JOB-R6"]["new_matches"]
    assert [r for r, line in right.items() if not line["confirmed"]] == ["JOB-R2"]
    assert (out["right_jobs"], out["right_kept"], out["broken_jobs"], out["right_unconfirmed"]) == (4, 1, 3, 1)
    assert out["total"] == 3 and out["new_correct"] == 0           # the corrected jobs are counted apart
    assert [line["group"] for line in out["lines"]][:3] == ["fix"] * 3


def test_already_right_jobs_are_spread_over_clients_with_few_blanks(db_session, monkeypatch):
    tenant, group, tdoc, mark, _ = _field(db_session)
    for i in range(4):
        _right_job(db_session, tenant, group, tdoc, mark, f"JOB-N{i}", f"N{i}", importer="NOKIA")
    _right_job(db_session, tenant, group, tdoc, mark, "JOB-J0", "J0", importer="JUNIPER")
    for i in range(3):
        _right_job(db_session, tenant, group, tdoc, mark, f"JOB-B{i}", "", importer=f"BLANK CO {i}")
    monkeypatch.setattr(prompt_fix, "RIGHT_JOBS", 4)
    monkeypatch.setattr(prompt_fix, "RIGHT_BLANKS", 1)
    lines = prompt_fix._right_lines(db_session, group.id, tdoc.id, "HBL No", set())
    refs = [line["job_reference"] for line in lines]
    assert len(refs) == 4 and "JOB-J0" in refs
    assert sum(r.startswith("JOB-B") for r in refs) == 1
    assert sum(r.startswith("JOB-N") for r in refs) == 2         # Nokia twice, not four times


def test_confirmed_right_jobs_are_taken_before_jobs_sent_without_review(db_session, monkeypatch):
    tenant, group, tdoc, mark, _ = _field(db_session)
    for i in range(3):
        _right_job(db_session, tenant, group, tdoc, mark, f"JOB-A{i}", f"A{i}", auto=True, importer=f"AUTO {i}")
    _right_job(db_session, tenant, group, tdoc, mark, "JOB-OK", "OK1", importer="REVIEWED CO")
    monkeypatch.setattr(prompt_fix, "RIGHT_JOBS", 2)
    lines = prompt_fix._right_lines(db_session, group.id, tdoc.id, "HBL No", set())
    assert lines[0]["job_reference"] == "JOB-OK" and lines[0]["confirmed"]
    assert len(lines) == 2 and not lines[1]["confirmed"]


def test_explain_says_where_the_operators_value_really_is_reading_every_document_of_the_job(
        db_session, session_factory, monkeypatch):
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    tenant, group, tdoc, mark, fvs = _field(db_session)
    pl = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Packing List", doc_type="PL")
    db_session.add(pl)
    db_session.commit()
    db_session.add(JobDocument(tenant_id=tenant.id, job_id=fvs[0].job_id, template_document_id=pl.id,
                               file_path="pl.pdf", page_count=1, original_name="pl.pdf"))
    db_session.commit()
    def doc_text(jd):
        return "COO: CN" if jd.template_document_id == pl.id else "HAWB 95670"

    sent = {}

    def fake(**kw):
        sent.update(kw)
        content = ('{"where": "other_document", "document": "Packing List - pl.pdf", "evidence": "COO: CN", '
                   '"reason": "Not on the waybill.", "fix": "Read it from the packing list."}')
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    monkeypatch.setattr(prompt_fix, "_doc_text", doc_text)
    monkeypatch.setattr(prompt_fix, "TEST_WORKERS", 1)
    monkeypatch.setattr(prompt_fix, "extraction_model", lambda db: ("gpt-4o-mini", False))
    monkeypatch.setattr("app.core.llm.create_chat_completion_with_retry", fake)
    out = prompt_fix.explain(session_factory, group.id, tdoc.id, "HBL No", "Return the HAWB.",
                             [{"job_id": fvs[0].job_id, "job_reference": "JOB-C0", "job_document_id": fvs[0].job_document_id,
                               "row_index": None, "new_value": "", "corrected_value": "9AN5670"}])
    job = out["jobs"][0]
    assert (job["where"], job["document"], job["fix"]) == ("other_document", "Packing List - pl.pdf", "Read it from the packing list.")
    assert out["counts"]["other_document"] == 1
    user_text = sent["messages"][1]["content"]
    user_text = user_text if isinstance(user_text, str) else " ".join(str(p) for p in user_text)
    assert "THE FIELD IS READ FROM THIS DOCUMENT" in user_text and "COO: CN" in user_text   # every document went
    assert user_text.index("HAWB 95670") < user_text.index("COO: CN")                    # its own document first


def test_explain_refuses_when_nothing_is_wrong(session_factory, db_session):
    _t, group, tdoc, _m, _ = _field(db_session)
    with pytest.raises(HTTPException):
        prompt_fix.explain(session_factory, group.id, tdoc.id, "HBL No", "x", [])
