"""Recognising a pre-alert that announces a BL this customer already sent us.

The rule is narrow on purpose: the SAME normalised BL, from the SAME sender, inside the
window, on a message that actually became a job. Each of those four matters, and each has a
test here - a check that fires too easily silently drops a real shipment, which is far worse
than the duplicate job it was trying to prevent.
"""
from datetime import datetime, timedelta, timezone

from app.core.duplicate_bl import DUPLICATE_WINDOW_DAYS, already_queued, find_original
from app.models.duplicate_email import DuplicateEmail
from app.models.email_seen import EmailSeen
from tests.conftest import make_tenant

NOW = datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc)


def _seen(db, *, bl, sender, job_id="job-1", days_ago=1, verdict="matched"):
    row = EmailSeen(message_id=f"<{bl}-{sender}-{days_ago}-{job_id}@x>", sender=sender,
                    subject=f"BL NO: {bl}", verdict=verdict, bl_number=bl, job_id=job_id)
    db.add(row)
    db.flush()
    # created_at is server-side; set it explicitly so the window can actually be tested.
    row.created_at = NOW - timedelta(days=days_ago)
    db.commit()
    return row


def test_the_same_bl_from_the_same_sender_is_a_duplicate(db_session):
    _seen(db_session, bl="1078317130", sender="ops@4slogistics.com", days_ago=3)
    got = find_original(db_session, bl_number="1078317130",
                        sender="ops@4slogistics.com", now=NOW)
    assert got is not None
    assert got.job_id == "job-1"


def test_a_different_sender_is_not_a_duplicate(db_session):
    """Two customers can legitimately quote the same carrier reference. The comparison is
    per account, which is what the requirement asks for."""
    _seen(db_session, bl="1078317130", sender="ops@4slogistics.com", days_ago=3)
    assert find_original(db_session, bl_number="1078317130",
                         sender="someone@else.com", now=NOW) is None


def test_a_different_bl_is_not_a_duplicate(db_session):
    _seen(db_session, bl="1078317130", sender="ops@4slogistics.com", days_ago=3)
    assert find_original(db_session, bl_number="1078317131",
                         sender="ops@4slogistics.com", now=NOW) is None


def test_older_than_the_window_is_not_a_duplicate(db_session):
    """A shipment genuinely repeating months later is a new job, not a re-send."""
    _seen(db_session, bl="1078317130", sender="ops@4slogistics.com",
          days_ago=DUPLICATE_WINDOW_DAYS + 2)
    assert find_original(db_session, bl_number="1078317130",
                         sender="ops@4slogistics.com", now=NOW) is None


def test_just_inside_the_window_still_counts(db_session):
    _seen(db_session, bl="1078317130", sender="ops@4slogistics.com",
          days_ago=DUPLICATE_WINDOW_DAYS - 1)
    assert find_original(db_session, bl_number="1078317130",
                         sender="ops@4slogistics.com", now=NOW) is not None


def test_an_earlier_mail_that_never_became_a_job_is_not_something_to_duplicate(db_session):
    """It was ignored, or it failed before a job existed. There is nothing for a second copy
    to be a duplicate OF, and blocking it would lose the shipment entirely."""
    row = _seen(db_session, bl="1078317130", sender="ops@4slogistics.com", days_ago=2)
    row.job_id = None
    db_session.commit()
    assert find_original(db_session, bl_number="1078317130",
                         sender="ops@4slogistics.com", now=NOW) is None


def test_the_oldest_match_is_reported_as_the_original(db_session):
    """Three copies of one pre-alert: the FIRST one is the job the others duplicate, and is
    what the screen has to name."""
    _seen(db_session, bl="BL9", sender="ops@x.com", job_id="job-first", days_ago=9)
    _seen(db_session, bl="BL9", sender="ops@x.com", job_id="job-second", days_ago=4)
    got = find_original(db_session, bl_number="BL9", sender="ops@x.com", now=NOW)
    assert got.job_id == "job-first"


def test_nothing_to_compare_is_never_a_duplicate(db_session):
    assert find_original(db_session, bl_number="", sender="ops@x.com", now=NOW) is None
    assert find_original(db_session, bl_number="BL9", sender="", now=NOW) is None


def test_a_message_already_in_the_queue_is_recognised(db_session):
    """A mailbox re-poll must not stack up copies of the same duplicate."""
    tenant = make_tenant(db_session)
    db_session.add(DuplicateEmail(message_id="<dup-1@x>", tenant_id=tenant.id,
                                  sender="ops@x.com", subject="BL NO: BL9",
                                  bl_number="BL9", status="pending"))
    db_session.commit()
    assert already_queued(db_session, "<dup-1@x>") is True
    assert already_queued(db_session, "<never-seen@x>") is False


def test_a_handled_duplicate_is_still_recognised(db_session):
    """Deleted or processed, the row stays - so the same message arriving a third time is
    not queued all over again for someone to decide a second time."""
    tenant = make_tenant(db_session)
    db_session.add(DuplicateEmail(message_id="<dup-2@x>", tenant_id=tenant.id,
                                  sender="ops@x.com", subject="BL NO: BL9",
                                  bl_number="BL9", status="deleted"))
    db_session.commit()
    assert already_queued(db_session, "<dup-2@x>") is True


# ---- two copies arriving at the same moment (production, 28 Nov 2026: one HAWB, two jobs)

def _claimed(db, *, mid, bl="1078971533", sender="airimport@4slogistics.com",
             seconds_ago=0, verdict="working"):
    from app.models.email_seen import EmailSeen

    row = EmailSeen(message_id=mid, sender=sender, subject=f"HAWB: {bl}", verdict=verdict,
                    bl_number=bl)
    db.add(row)
    db.flush()
    at = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
    row.created_at = at
    row.updated_at = at
    db.commit()
    return row


def test_a_later_copy_waits_while_the_first_is_being_read(db_session):
    from app.core.duplicate_bl import copy_being_read

    _claimed(db_session, mid="<first@x>", seconds_ago=20)
    _claimed(db_session, mid="<second@x>", seconds_ago=5)
    got = copy_being_read(db_session, bl_number="1078971533",
                          sender="airimport@4slogistics.com", message_id="<second@x>")
    assert got is not None and got.message_id == "<first@x>"


def test_the_first_copy_does_not_wait_for_the_later_one(db_session):
    from app.core.duplicate_bl import copy_being_read

    _claimed(db_session, mid="<first@x>", seconds_ago=20)
    _claimed(db_session, mid="<second@x>", seconds_ago=5)
    assert copy_being_read(db_session, bl_number="1078971533",
                           sender="airimport@4slogistics.com", message_id="<first@x>") is None


def test_two_copies_claimed_in_the_same_instant_never_both_wait(db_session):
    from app.core.duplicate_bl import copy_being_read

    _claimed(db_session, mid="<aaa@x>", seconds_ago=3)
    b = _claimed(db_session, mid="<bbb@x>", seconds_ago=3)
    a = db_session.query(type(b)).filter_by(message_id="<aaa@x>").one()
    b.created_at = a.created_at
    db_session.commit()
    waits = [copy_being_read(db_session, bl_number="1078971533", sender="airimport@4slogistics.com",
                             message_id=m) is not None for m in ("<aaa@x>", "<bbb@x>")]
    assert waits == [False, True]


def test_a_crashed_claim_does_not_hold_a_copy_back(db_session):
    from app.core.duplicate_bl import copy_being_read
    from app.core.email_puller import CLAIM_STALE_MINUTES

    _claimed(db_session, mid="<first@x>", seconds_ago=(CLAIM_STALE_MINUTES + 5) * 60)
    _claimed(db_session, mid="<second@x>", seconds_ago=5)
    assert copy_being_read(db_session, bl_number="1078971533",
                           sender="airimport@4slogistics.com", message_id="<second@x>") is None


def test_a_finished_first_copy_is_left_to_find_original(db_session):
    """Once the first copy is done it is no longer 'being read' - the normal duplicate check
    (find_original, on its job) takes over."""
    from app.core.duplicate_bl import copy_being_read

    _claimed(db_session, mid="<first@x>", seconds_ago=20, verdict="matched")
    _claimed(db_session, mid="<second@x>", seconds_ago=5)
    assert copy_being_read(db_session, bl_number="1078971533",
                           sender="airimport@4slogistics.com", message_id="<second@x>") is None


def test_another_sender_or_bl_is_not_a_copy(db_session):
    from app.core.duplicate_bl import copy_being_read

    _claimed(db_session, mid="<first@x>", seconds_ago=20)
    _claimed(db_session, mid="<second@x>", seconds_ago=5, bl="1079006993")
    _claimed(db_session, mid="<third@x>", seconds_ago=5, sender="other@x.com")
    for mid, bl, sender in (("<second@x>", "1079006993", "airimport@4slogistics.com"),
                            ("<third@x>", "1078971533", "other@x.com")):
        assert copy_being_read(db_session, bl_number=bl, sender=sender, message_id=mid) is None


def _job_for(db, tenant):
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    group = TemplateGroup(tenant_id=tenant.id, name=f"Air Import {tenant.name}", status="approved")
    db.add(group)
    db.flush()
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=f"JOB-{tenant.name}", status="completed")
    db.add(job)
    db.commit()
    return job


def test_the_same_bl_for_the_same_customer_from_another_sender_is_a_duplicate(db_session):
    """Production, 10 Dec 2026: HAWB K781770 forwarded by hand (From = the customer's own staff)
    and, five hours later, copied unchanged by Mail intake (From = the agent) - two jobs."""
    t = make_tenant(db_session, name="4S")
    job = _job_for(db_session, t)
    _seen(db_session, bl="K781770", sender="airimport@4slogistics.com", job_id=job.id, days_ago=0)
    got = find_original(db_session, bl_number="K781770", sender="madavan@kuehne-nagel.com",
                        tenant_id=t.id, now=NOW + timedelta(hours=5))
    assert got is not None and got.job_id == job.id


def test_the_same_bl_for_another_customer_is_not_a_duplicate(db_session):
    mine, other = make_tenant(db_session, name="4S"), make_tenant(db_session, name="Other")
    job = _job_for(db_session, other)
    _seen(db_session, bl="K781770", sender="ops@other.com", job_id=job.id, days_ago=1)
    assert find_original(db_session, bl_number="K781770", sender="agent@kuehne-nagel.com",
                         tenant_id=mine.id, now=NOW) is None
