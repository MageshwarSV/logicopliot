"""Switching a mail intake mailbox On starts it from that moment (24 Dec 2026).

"Start pulling from" was always on the page; nothing ever filled it in. A mailbox switched On
with it empty reads every mail it holds, however old - 4S's shipments of 18 December came back
as new jobs on the 24th and the ERP refused them one by one, "A job already exists for the
Importer ...". Unless a moment is given, switching On now means from now."""
from datetime import datetime, timedelta, timezone

from app.api.v1.mail_intake import start_moment

NOW = datetime(2026, 12, 24, 13, 0, tzinfo=timezone.utc)
EARLIER = NOW - timedelta(days=10)


def test_switching_on_with_nothing_set_starts_from_now():
    assert start_moment(switching_on=True, current=None, given=None, now=NOW) == NOW


def test_a_mailbox_that_already_has_a_moment_is_never_moved():
    assert start_moment(switching_on=True, current=EARLIER, given=None, now=NOW) is None


def test_a_moment_given_in_the_same_breath_wins():
    assert start_moment(switching_on=True, current=None, given=EARLIER.isoformat(), now=NOW) is None


def test_pausing_or_watching_sets_nothing():
    for on in (False,):
        assert start_moment(switching_on=on, current=None, given=None, now=NOW) is None


def test_it_defaults_to_the_real_clock_when_no_now_is_passed():
    got = start_moment(switching_on=True, current=None, given=None)
    assert got is not None and got.tzinfo is not None
    assert abs((datetime.now(timezone.utc) - got).total_seconds()) < 5
