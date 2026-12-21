"""Visiting card -> a new lead's fields (2026-12-21, Sales in the Cargora Support phone app).

read_card(image bytes, mime) asks the vision model once to read the card and returns only the lead
fields the Add lead screen has, as plain text. Nothing is saved here: the salesperson checks the fields,
and Add lead (POST /sales/leads) keeps the usual duplicate check. The photo is not kept.
"""
from __future__ import annotations

import base64
import json
import re

from app.core.config import get_settings

FIELDS = ("company", "contact_name", "contact_role", "phone", "alt_phone", "email", "website", "city", "area", "address")
MAX_BYTES = 8_000_000
PROMPT = """This photo is a business / visiting card of an Indian company (often a customs broker or freight forwarder).
Read it and answer JSON only, with these keys (empty string when the card does not show it):
company        the company name as printed
contact_name   the person's name
contact_role   the person's designation
phone          the person's mobile number, digits only with country code dropped (10 digits for India)
alt_phone      another phone or landline, digits only
email          one email address
website        the website
city           the city
area           the area / locality within the city
address        the full postal address on one line
Do not guess: copy only what is printed."""


def _digits(v: str) -> str:
    d = re.sub(r"\D", "", v or "")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d


def clean(data: dict) -> dict:
    out = {k: str(data.get(k) or "").strip()[:300] for k in FIELDS}
    out["phone"], out["alt_phone"] = _digits(out["phone"]), _digits(out["alt_phone"])
    if out["email"] and "@" not in out["email"]:
        out["email"] = ""
    return out


def read_card(image: bytes, mime: str = "image/jpeg") -> dict:
    """One AI call. Raises on a failed call (the endpoint turns it into a message)."""
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    model = get_settings().vision_engine_model
    b64 = base64.b64encode(image).decode()
    resp = create_chat_completion_with_retry(
        timeout=60, model=model, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]}],
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=800),
    )
    return clean(json.loads(resp.choices[0].message.content or "{}"))
