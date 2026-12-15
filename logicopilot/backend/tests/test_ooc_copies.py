"""ICEGATE copy mails sorted by type from the subject, with the BE number and date (app/core/icegate_copies.py)."""
from app.core import icegate_copies as ic


def test_kinds_and_numbers_from_real_subjects():
    s = "Electronic Final OOC copy of BOE for  Bill of Entry   No9606705Dt15122026"
    assert ic.kind_of(s) == "ooc_boe"
    assert ic.number_and_date(s) == ("9606705", "15-12-2026")
    assert ic.kind_of("Electronic First copy of SB   for Shipping Bill     No9606557Dt15122026") == "first_sb"
    assert ic.kind_of("Electronic Final  LEO copy of SB   for Shipping Bill     No1Dt1") == "leo_sb"
    assert ic.kind_of("Electronic eGatepass copy of BOE for Bill of Entry No1234567Dt01122026") == "gatepass_boe"
    assert ic.kind_of("Bill of Entry Examination Instructions") == "exam"
    assert ic.kind_of("OTP for email verification") == "other"
    assert ic.number_and_date("no number here") == ("", "")
