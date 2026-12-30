"""The optional `model` parameter added to all four extraction.py readers for the
vision-engine toggle. Purely additive: every existing caller (including the Template
Wizard's demo_extract/test-extract endpoints) omits it and must see zero behavior change -
proven here by confirming the default falls back to settings.openai_model exactly as before.
A caller that DOES pass it must have that model reach both the API call itself and the
reasoning-safe parameter translation (temperature/max_tokens)."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.core.extraction import (
    extract_document_fields,
    extract_document_fields_from_images,
    extract_document_rows,
    extract_document_rows_from_images,
)

_FIELDS = [{"label": "invoice_number", "prompt": "the invoice number", "variations": []}]


def _fake_fields_client():
    client = MagicMock()
    client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content='{"invoice_number": "INV123"}'))]
    )
    return client


def _fake_rows_client():
    client = MagicMock()
    client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content='{"rows": [{"invoice_number": "INV123"}]}'))]
    )
    return client


def _settings():
    return SimpleNamespace(openai_api_key="test-key", openai_model="gpt-4o-mini")


def test_extract_document_fields_defaults_to_the_configured_model_when_omitted():
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_fields("INVOICE NO: INV123", _FIELDS)
    assert client.chat.completions.create.call_args.kwargs["model"] == "gpt-4o-mini"
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0
    assert client.chat.completions.create.call_args.kwargs["max_tokens"] == 800


def test_extract_document_fields_respects_an_override_model():
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_fields("INVOICE NO: INV123", _FIELDS, model="gpt-5-mini")
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5-mini"
    # Reasoning-safe translation must have applied: no temperature, renamed+enlarged budget.
    assert "temperature" not in kwargs
    assert kwargs["max_completion_tokens"] == 800 * 6


def test_extract_document_rows_defaults_unchanged_when_model_omitted():
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_rows("INVOICE NO: INV123", _FIELDS)
    assert client.chat.completions.create.call_args.kwargs["model"] == "gpt-4o-mini"
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0


def test_extract_document_rows_respects_an_override_model():
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_rows("INVOICE NO: INV123", _FIELDS, model="gpt-5-mini")
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5-mini"
    assert "temperature" not in kwargs
    assert kwargs["max_completion_tokens"] == 3000 * 6


def test_fields_from_images_defaults_unchanged_when_model_omitted(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_fields_from_images([img], _FIELDS)
    assert client.chat.completions.create.call_args.kwargs["model"] == "gpt-4o-mini"
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0


def test_fields_from_images_respects_an_override_model(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_fields_from_images([img], _FIELDS, model="gpt-5-mini")
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5-mini"
    assert "temperature" not in kwargs
    assert kwargs["max_completion_tokens"] == 900 * 6


def test_rows_from_images_defaults_unchanged_when_model_omitted(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_rows_from_images([img], _FIELDS)
    assert client.chat.completions.create.call_args.kwargs["model"] == "gpt-4o-mini"
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0


def test_rows_from_images_respects_an_override_model(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client):
        extract_document_rows_from_images([img], _FIELDS, model="gpt-5-mini")
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5-mini"
    assert "temperature" not in kwargs
    assert kwargs["max_completion_tokens"] == 3000 * 6


# --- tenant_id routing: the same additive-parameter contract as `model` above -------------
#
# Each of the four readers threads an optional tenant_id through to get_openai_client, so a
# per-tenant OpenAI key (TenantExtractionConfig.openai_key_mode == "own") is actually used.
# Omitted entirely (every Template Wizard demo_extract/test-extract call site) must stay None -
# the exact same "stays on the global pool unconditionally" guarantee `model` already has.

def test_extract_document_fields_passes_tenant_id_through_to_the_pool():
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client), \
         patch("app.core.openai_pool.get_openai_client", return_value=(client, "default")) as mock_pool:
        extract_document_fields("INVOICE NO: INV123", _FIELDS, tenant_id="tenant-xyz")
    assert mock_pool.call_args.kwargs["tenant_id"] == "tenant-xyz"


def test_extract_document_fields_tenant_id_defaults_to_none_when_omitted():
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client), \
         patch("app.core.openai_pool.get_openai_client", return_value=(client, "default")) as mock_pool:
        extract_document_fields("INVOICE NO: INV123", _FIELDS)
    assert mock_pool.call_args.kwargs["tenant_id"] is None


def test_extract_document_rows_passes_tenant_id_through_to_the_pool():
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client), \
         patch("app.core.openai_pool.get_openai_client", return_value=(client, "default")) as mock_pool:
        extract_document_rows("INVOICE NO: INV123", _FIELDS, tenant_id="tenant-xyz")
    assert mock_pool.call_args.kwargs["tenant_id"] == "tenant-xyz"


def test_fields_from_images_passes_tenant_id_through_to_the_pool(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_fields_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client), \
         patch("app.core.openai_pool.get_openai_client", return_value=(client, "default")) as mock_pool:
        extract_document_fields_from_images([img], _FIELDS, tenant_id="tenant-xyz")
    assert mock_pool.call_args.kwargs["tenant_id"] == "tenant-xyz"


def test_rows_from_images_passes_tenant_id_through_to_the_pool(tmp_path):
    img = tmp_path / "page_1.png"
    img.write_bytes(b"\x89PNG\r\n")
    client = _fake_rows_client()
    with patch("app.core.extraction.get_settings", return_value=_settings()), \
         patch("openai.OpenAI", return_value=client), \
         patch("app.core.openai_pool.get_openai_client", return_value=(client, "default")) as mock_pool:
        extract_document_rows_from_images([img], _FIELDS, tenant_id="tenant-xyz")
    assert mock_pool.call_args.kwargs["tenant_id"] == "tenant-xyz"


def test_the_last_pages_of_a_long_document_are_read_too(tmp_path):
    """JOB-827577: the total of an 8-page invoice is on page 8, and only the first six were looked at."""
    import base64

    pages = []
    for n in range(1, 11):
        pages.append(tmp_path / f"page_{n}.png")
        pages[-1].write_bytes(b"page %d" % n)

    def sent(count):
        client = _fake_fields_client()
        with patch("app.core.extraction.get_settings", return_value=_settings()), \
             patch("openai.OpenAI", return_value=client):
            extract_document_fields_from_images(pages[:count], _FIELDS)
        content = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        return [int(base64.b64decode(c["image_url"]["url"].split(",")[1]).split()[1])
                for c in content if c["type"] == "image_url"]

    assert sent(3) == [1, 2, 3]
    assert sent(6) == [1, 2, 3, 4, 5, 6]
    assert sent(7) == [1, 2, 3, 4, 5, 6, 7]
    assert sent(8) == [1, 2, 3, 4, 5, 6, 7, 8]
    assert sent(10) == [1, 2, 3, 4, 5, 6, 9, 10]


def test_a_long_text_keeps_its_end():
    from app.core.extraction import EXACT_TEXT_MAX_CHARS, _start_and_end

    assert _start_and_end("short") == "short"
    text = "INVOICE 1 " + "x" * (2 * EXACT_TEXT_MAX_CHARS) + " Total 172,623.12"
    cut = _start_and_end(text)
    assert cut.startswith("INVOICE 1") and cut.endswith("Total 172,623.12")
    assert len(cut) < EXACT_TEXT_MAX_CHARS + 10
