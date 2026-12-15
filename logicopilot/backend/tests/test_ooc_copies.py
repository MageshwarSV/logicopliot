"""OOC Copy Automation, first step: ICEGATE copy mails sorted by type, read from the Mail intake log."""
from datetime import datetime, timedelta, timezone

from app.core import icegate_copies as ic
from app.core.mail_crypto import encrypt_secret
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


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


def test_overview_counts_and_latest_ooc(client, db_session):
    t = make_tenant(db_session, name="4S")
    src = MailIntakeSource(tenant_id=t.id, email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("y"), mode="watch", folder="INBOX")
    db_session.add(src)
    db_session.commit()
    now = datetime.now(timezone.utc)
    subjects = ["Electronic Final OOC copy of BOE for Bill of Entry No1111111Dt14122026",
                "Electronic Final OOC copy of BOE for Bill of Entry No2222222Dt15122026",
                "Electronic First copy of BOE for Bill of Entry No2222222Dt15122026",
                "OTP for email verification"]
    for i, s in enumerate(subjects):
        db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id=f"m{i}", subject=s,
                                     sender="icegate@icegate.gov.in", decision="skipped",
                                     created_at=now - timedelta(minutes=10 - i)))
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id="old", decision="skipped",
                                 subject=subjects[0], created_at=now - timedelta(days=30)))
    db_session.commit()

    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-ooc@x.com")
    assert login(client, ta.email).status_code == 200
    assert client.get("/api/v1/ooc-copies/overview").status_code == 403

    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooc@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.get("/api/v1/ooc-copies/overview", params={"source_id": src.id, "days": 7}).json()
    assert r["source"]["email"] == "imp1@4s.com" and r["source"]["tenant"] == "4S"
    assert r["total"] == 4
    assert {k["kind"]: k["count"] for k in r["kinds"]} == {"ooc_boe": 2, "first_boe": 1, "other": 1}
    assert [x["be_no"] for x in r["latest_ooc"]] == ["2222222", "1111111"]
    assert r["latest_ooc"][0]["be_date"] == "15-12-2026"
