"""A Word file (.doc/.docx) attached straight to a pre-alert mail is taken: turned into a PDF
(office_convert, the same step Smart Upload and a Word file inside a zip already had), then
classified and placed like any other attachment.

Found live 2026-12-01, JOB-060872: the mail carried "H-TPEA2669201-21710273745-...DOC" holding
the three invoices and their packing lists. Only PDF/image/zip attachments were read, so the Word
file was dropped without a trace and the job had no invoice at all.
"""
from email.message import EmailMessage
from unittest.mock import patch

from app.core.email_puller import ATTACH_EXTS, _extract_attachments, _process_one_message
from app.models.job import Job, JobDocument
from tests.test_excel_intake import _pdf, _template

WORD = "H-TPEA2669201-21710273745-20261130_100008.DOC"


def _mail(attachments: list[tuple[str, bytes, str]]) -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = f"<word-{len(attachments)}@example.com>"
    msg["From"] = "agent@example.com"
    msg["Subject"] = "<FLEX> PRE-ALERT DOC. M: 217-10273745 H: TPEA2669201"
    msg.set_content("Please find attached.")
    for name, data, subtype in attachments:
        msg.add_attachment(data, maintype="application", subtype=subtype, filename=name)
    return msg.as_bytes()


def test_word_attachments_are_no_longer_filtered_out():
    raw = _mail([("awb.pdf", b"%PDF", "pdf"), (WORD, b"\xd0\xcf\x11\xe0", "msword"),
                 ("notes.docx", b"PK", "vnd.openxmlformats-officedocument.wordprocessingml.document")])
    import email

    names = [n for n, _ in _extract_attachments(email.message_from_bytes(raw))]
    assert names == ["awb.pdf", WORD, "notes.docx"]
    assert {".doc", ".docx"} <= ATTACH_EXTS


def test_a_word_file_on_the_mail_is_converted_classified_and_placed(db_session, tmp_path):
    _group, inv, _pl, ctx = _template(db_session, "legacy")
    converted = tmp_path / "converted.pdf"
    converted.write_bytes(_pdf("Gold Circuit Electronics Invoice NO: 2490658"))
    seen: list[str] = []

    def _convert(src, work_dir, out_dir):
        seen.append(src.suffix)
        return converted

    def _assign(prepared, cand_slots, **_kw):
        # The converted Word file is the invoice; the PDF waybill is not placed in this template.
        return [[{"key": inv.id, "pages": [1], "evidence": "invoice"}] if p["name"].endswith("100008.pdf")
                else [] for p in prepared]

    raw = _mail([("awb.pdf", _pdf("House Air Waybill TPEA2669201"), "pdf"),
                 (WORD, b"\xd0\xcf\x11\xe0 a Word 97 file", "msword")])
    with patch("app.core.office_convert.convert_word_to_pdf", side_effect=_convert), \
         patch("app.core.docai.ocr_page_image", return_value={"text": "Invoice NO: 2490658", "tokens": []}), \
         patch("app.core.classifier_air_import.assign_documents_detailed", side_effect=_assign), \
         patch("app.api.v1.jobs.run_extraction"):
        result = _process_one_message(
            db_session, b"1", raw, ctx, mail_email=None, mail_app_password=None, mail_host=None,
            extraction_engine="gpt5_mini_vision", vision_engine_model="gpt-5-mini",
            custom_filter_texts=[], reexamine=False,
        )

    assert result and result.get("job_id"), result
    assert seen == [".doc"]
    job = db_session.get(Job, result["job_id"])
    placed = (db_session.query(JobDocument)
              .filter(JobDocument.job_id == job.id, JobDocument.template_document_id == inv.id,
                      JobDocument.file_path.isnot(None)).all())
    assert [d.original_name for d in placed] == ["H-TPEA2669201-21710273745-20261130_100008.pdf"]
