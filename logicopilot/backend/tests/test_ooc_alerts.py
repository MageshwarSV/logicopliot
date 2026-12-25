"""Production Support alert: an OOC copy that did not reach its customer (app/core/support_alerts._ooc_alerts)."""
import itertools
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401 - all models
from app.core import support_alerts as sa
from app.models.ooc_copies import OocCopy, OocMailbox
from app.models.support_activity import SupportActivity
from app.models.tenant import Tenant

NOW = datetime.now(timezone.utc)
_n = itertools.count(1)


@pytest.fixture()
def db(monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool)
    for m in (Tenant, OocMailbox, OocCopy, SupportActivity):
        m.__table__.create(eng)
    with Session(eng) as s:
        yield s


def box(db, **kw):
    mb = OocMailbox(**{"tenant_id": "t1", "email": f"b{next(_n)}@x.in", "name": "Imports", "host": "h", "mode": "on",
                       "app_password_encrypted": "-", "live_from": NOW - timedelta(days=20), "last_check_at": NOW, **kw})
    db.add(mb)
    db.flush()
    return mb


def copy(db, mb, status, hours, **kw):
    c = OocCopy(**{"tenant_id": "t1", "mailbox_id": mb.id, "message_id": f"m{next(_n)}", "be_no": str(next(_n)),
                   "status": status, "received_at": NOW - timedelta(hours=hours), **kw})
    db.add(c)
    db.flush()
    return c


def keys(db):
    return [k for k, _ in sa._ooc_alerts(db, NOW)]


def tell(db, found, hours=0):
    for k, t in found:
        db.add(SupportActivity(kind="alert", text=t, alert_key=k, created_at=NOW - timedelta(hours=hours)))
    db.flush()


def test_customers_without_email_come_in_one_alert(db):
    mb = box(db)
    copy(db, mb, "no_email", 1, quotation="ACME LTD", quotation_branch="NORTH", be_no="501")
    copy(db, mb, "no_email", 2, quotation="ACME LTD", quotation_branch="NORTH", be_no="502")
    copy(db, mb, "no_email", 2, quotation="ACME LTD", quotation_branch="NORTH", be_no="502")     # mailed twice
    copy(db, mb, "no_email", 1, quotation="ACME LTD", quotation_branch="NORTH NEW", be_no="503")
    (key, text), = sa._ooc_alerts(db, NOW)
    assert key.startswith("ooc_email:") and "2 customer(s)" in text
    assert "- ACME LTD (NORTH): BE 502, 501\n" in text and "- ACME LTD (NORTH NEW): BE 503" in text


def test_only_what_was_not_told_and_again_after_a_day(db):
    mb = box(db)
    first = copy(db, mb, "no_email", 1, quotation="A")
    tell(db, sa._ooc_alerts(db, NOW), hours=2)
    assert keys(db) == []
    copy(db, mb, "no_email", 1, quotation="B", be_no="9")
    (_, text), = sa._ooc_alerts(db, NOW)
    assert "- B: BE 9" in text and "- A:" not in text
    first.status = "sent"                              # one put right: no new alert for it
    tell(db, sa._ooc_alerts(db, NOW))
    assert keys(db) == []
    mb.last_check_at = NOW + timedelta(hours=25)
    (_, text), = sa._ooc_alerts(db, NOW + timedelta(hours=25))
    assert "- B: BE 9" in text and "- A:" not in text


def test_a_long_list_comes_in_parts_and_fits(db):
    mb = box(db)
    for i in range(20):
        copy(db, mb, "no_email", 1, quotation=f"CUSTOMER {i:02d} " + "X" * 60, quotation_branch="BRANCH")
    seen = ""
    for _ in range(2):
        found = sa._ooc_alerts(db, NOW)
        assert len(found) == 1 and len(found[0][1]) <= 2000
        seen += found[0][1]
        tell(db, found)
    assert all(f"CUSTOMER {i:02d}" in seen for i in range(20)) and keys(db) == []


def test_send_error_at_once_but_matching_gets_time(db):
    mb = box(db)
    copy(db, mb, "error", 0, be_no="71", reason="Could not send: timeout")
    copy(db, mb, "no_quotation", 1, be_no="72")
    copy(db, mb, "no_job", 5, be_no="73")
    (key, text), = sa._ooc_alerts(db, NOW)
    assert key.startswith("ooc_copy:")
    assert "BE 71: Could not send: timeout" in text and "BE 73: no ERP job" in text and "BE 72" not in text
    tell(db, [(key, text)], hours=80)
    assert keys(db) == []                              # a copy is told once


def test_quiet_for_sent_old_before_live_and_mailboxes_not_on(db):
    mb = box(db, live_from=NOW - timedelta(days=1))
    copy(db, mb, "sent", 1)
    copy(db, mb, "duplicate", 1)
    copy(db, mb, "no_email", 30)                       # before Live from
    copy(db, box(db), "no_email", 24 * 4)              # older than the window
    copy(db, box(db, mode="watch"), "no_email", 1)
    copy(db, box(db, mode="paused", last_error="x"), "error", 1)
    copy(db, box(db, live_from=None), "no_email", 1)
    assert keys(db) == []


def test_mailbox_that_cannot_be_read_or_is_not_checked(db):
    a = box(db, last_error="LOGIN failed")
    b = box(db, last_check_at=NOW - timedelta(hours=2))
    box(db, last_check_at=NOW - timedelta(minutes=10))
    assert sorted(keys(db)) == sorted([f"ooc_box:{a.id}", f"ooc_box:{b.id}"])


def test_mailbox_alert_repeats_hourly_as_the_others(db):
    def told(key, hours):
        db.add(SupportActivity(kind="alert", text="x", alert_key=key, created_at=NOW - timedelta(hours=hours)))
        db.flush()
        return sa._recent(db, key)

    assert told("ooc_email:a", 20) and not told("ooc_email:b", 25)
    assert told("ooc_copy:a:error", 80)
    assert not told("ooc_box:a", 2) and not told("down:db", 2)      # hourly, as before


def test_keys_fit_the_column(db):
    mb = box(db)
    copy(db, mb, "no_quotation", 9)
    copy(db, mb, "no_email", 9, quotation="Q" * 250, quotation_branch="B" * 250)
    assert all(len(k) <= 120 for k in keys(db))
