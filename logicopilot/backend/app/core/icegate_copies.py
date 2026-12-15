"""ICEGATE copy mails (OOC Copy Automation, first step: see what arrives).

ICEGATE mails a customs broker a copy at each stage of a Bill of Entry / Shipping Bill - the final
OOC (Out of Charge) copy, the first copy, the e-Gatepass copy, the LEO copy and so on. The subject
says which copy it is and carries the BE / SB number and date, e.g.
"Electronic Final OOC copy of BOE for Bill of Entry No1234567Dt15122026".

kind_of(subject)    -> the copy type key (see KINDS), or "other".
number_and_date()   -> ("1234567", "15-12-2026"), or ("", "").
Plain text matching only - no AI.
"""
import re

# (key, label, words that must be in the upper-cased subject). First match wins - order matters.
KINDS: list[tuple[str, str, str]] = [
    ("ooc_boe", "Final OOC copy (BOE)", "OOC COPY OF BOE"),
    ("first_boe", "First copy (BOE)", "FIRST COPY OF BOE"),
    ("gatepass_boe", "e-Gatepass copy (BOE)", "EGATEPASS COPY OF BOE"),
    ("tranship_boe", "e-Transhipment copy (BOE)", "ETRANSHIPMENT COPY OF BOE"),
    ("leo_sb", "Final LEO copy (SB)", "LEO COPY OF SB"),
    ("first_sb", "First copy (SB)", "FIRST COPY OF SB"),
    ("gatepass_sb", "e-Gatepass copy (SB)", "EGATEPASS COPY OF SB"),
    ("exam", "BE examination instructions", "EXAMINATION INSTRUCTIONS"),
    ("be_submission", "BE submission information", "BE SUBMISSION INFORMATION"),
    ("be_generated", "Bill of Entry number generated", "BILL OF ENTRY NUMBER GENERATED"),
    ("amendment", "BOE amendment", "AMENDMENT"),
]
LABELS = {k: label for k, label, _ in KINDS} | {"other": "Other mails"}

_NO_DT = re.compile(r"NO\s*\.?\s*(\d{5,})\s*DT\s*\.?\s*(\d{2})[-/.]?(\d{2})[-/.]?(\d{4})")


def _norm(subject: str) -> str:
    return " ".join((subject or "").upper().split())


def kind_of(subject: str) -> str:
    s = _norm(subject)
    for key, _label, words in KINDS:
        if words in s:
            return key
    return "other"


def number_and_date(subject: str) -> tuple[str, str]:
    m = _NO_DT.search(_norm(subject))
    if not m:
        return "", ""
    return m.group(1), f"{m.group(2)}-{m.group(3)}-{m.group(4)}"
