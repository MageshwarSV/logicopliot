"""FieldMark.copy_from_pdf_text: a ticked field is read again with the page pictures AND the
PDF's own text, its characters copied from the text (MAA/AI/39114, 23 Dec 2026 - the picture
read gave 118296060 / 1182960960 for a page printing 1182969060, and 12-Dec-2026 for 21.12.2026).
"""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core import extraction as X

# What the Avnet invoice's own text layer says (MAA/AI/39114, invoice 1).
PAGE_TEXT = (
    "Avnet Asia Pte Ltd\nCo. Reg. No. 199900292 C\n151 Lorong Chuan\n#05-03 New Tech Park\n"
    "Singapore 556741\nTax Invoice\n1182969060\nInvoice Date  21.12.2026\nP/O No.  86T104458\n"
    "Bill To\nFlextronics International\nManagement Services Ltd\n35 CYBERCITY, LEVEL 3\n"
)
FIELDS = [
    {"label": "Invoice No", "prompt": "The invoice number.", "variations": []},
    {"label": "Invoice Date", "prompt": "The invoice date.", "variations": []},
]


def _reply(data: dict):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(data)))])


@pytest.fixture
def page(tmp_path):
    p = tmp_path / "page_1.png"
    p.write_bytes(b"\x89PNG fake")
    return [p]


def test_a_typed_pdf_has_a_text_layer_a_scan_does_not():
    assert X.has_text_layer(PAGE_TEXT)
    assert not X.has_text_layer("")
    assert not X.has_text_layer("  4711989952  page 1  ")  # a scan with a stray parcel ID


def test_the_page_text_goes_with_the_pictures_and_its_values_come_back(page):
    sent = {}

    def fake(**kwargs):
        sent.update(kwargs)
        return _reply({"Invoice No": "1182969060", "Invoice Date": "21-Dec-2026"})

    with patch.object(X, "create_chat_completion_with_retry", fake), \
            patch.object(X.get_settings(), "openai_api_key", "x"):
        out = X.extract_exact_from_pdf_text(page, FIELDS, PAGE_TEXT, model="m", tenant_id="t")

    assert out == {"Invoice No": "1182969060", "Invoice Date": "21-Dec-2026"}
    content = sent["messages"][0]["content"]
    prompt = content[0]["text"]
    assert "PAGE TEXT" in prompt and "copy that value's characters from this text" in prompt
    assert "1182969060" in prompt and "21.12.2026" in prompt          # the PDF's own text is sent
    assert [c["type"] for c in content[1:]] == ["image_url"]          # with the page picture
    assert sent["tenant_id"] == "t" and sent["model"] == "m"


def test_a_scan_is_never_sent_and_nothing_is_returned(page):
    called = []
    with patch.object(X, "create_chat_completion_with_retry", lambda **k: called.append(k)), \
            patch.object(X.get_settings(), "openai_api_key", "x"):
        out = X.extract_exact_from_pdf_text(page, FIELDS, "page 1", model="m")
    assert called == []
    assert out == {"Invoice No": None, "Invoice Date": None}


def test_a_failed_call_returns_nothing_so_the_ordinary_read_is_kept(page):
    def boom(**kwargs):
        raise RuntimeError("rate limited")

    with patch.object(X, "create_chat_completion_with_retry", boom), \
            patch.object(X.get_settings(), "openai_api_key", "x"):
        out = X.extract_exact_from_pdf_text(page, FIELDS, PAGE_TEXT, model="m")
    assert out == {"Invoice No": None, "Invoice Date": None}


def test_blank_and_null_answers_are_none(page):
    with patch.object(X, "create_chat_completion_with_retry",
                      lambda **k: _reply({"Invoice No": "null", "Invoice Date": ""})), \
            patch.object(X.get_settings(), "openai_api_key", "x"):
        out = X.extract_exact_from_pdf_text(page, FIELDS, PAGE_TEXT, model="m")
    assert out == {"Invoice No": None, "Invoice Date": None}


def test_the_setting_is_off_for_every_field_until_ticked():
    from app.models.field_mark import FieldMark

    col = FieldMark.__table__.c.copy_from_pdf_text
    assert col.nullable is False and col.server_default is not None
