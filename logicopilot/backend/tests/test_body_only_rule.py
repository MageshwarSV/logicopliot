"""A rule may look only at the BODY. 4S's Chennai air export mailbox needs it (23 Dec 2026):
its subjects are booking references and cargo-movement threads that say nothing about
documents, and what marks a real one is the body asking 4S to share the checklist.

The rule is built through rule_view, as the real one is, so the test goes through the same
normalising (everything upper case, runs of spaces folded) rather than around it."""
from types import SimpleNamespace

from app.core.mail_intake import check_rule, mail_parts, rule_view


def _rule(**kw):
    base = dict(id="r1", name="checklist asked for in the body", must_contain=[], any_of=[],
                never_if=["Automatic reply", "RECALL"], senders_allowed=[], senders_blocked=[],
                to_contains=[], body_contains=[], has_attachment=False,
                attachment_name_contains=[], attachment_types=[], each_mail_new_from=None,
                destination_mailbox_id="m1")
    base.update(kw)
    return rule_view(SimpleNamespace(**base), destination_email="cargora.airexport@4slogistics.com")


def _mail(body: str, files=(("doc.pdf", "pdf"),)):
    parts = mail_parts(f"Subject: x\r\n\r\n{body}".encode())
    return lambda: {"body": parts["body"], "files": list(files)}


def test_a_body_only_rule_matches_on_the_body_alone():
    r = _rule(body_contains=["share the checklist"], has_attachment=True, attachment_types=["pdf"])
    ok, why = check_rule(r, "someone@kuehne-nagel.com",
                         "RE: CARGO MOVEMENT // MAA-LHR//157-38794685",
                         full=_mail("Hi, please share the checklist for this one."))
    assert ok, why


def test_it_does_not_match_when_the_body_does_not_say_it():
    r = _rule(body_contains=["share the checklist"], has_attachment=True, attachment_types=["pdf"])
    ok, why = check_rule(r, "someone@kuehne-nagel.com", "RE: CARGO MOVEMENT",
                         full=_mail("Rates for next week."))
    assert not ok
    assert "body lacks" in why


def test_the_subject_blocklist_still_wins():
    r = _rule(body_contains=["share the checklist"])
    ok, why = check_rule(r, "x@y.com", "Automatic reply: out today",
                         full=_mail("please share the checklist"))
    assert not ok
    assert "AUTOMATIC REPLY" in why.upper()


def test_a_body_rule_still_needs_its_attachment():
    r = _rule(body_contains=["share the checklist"], has_attachment=True, attachment_types=["pdf"])
    ok, why = check_rule(r, "x@y.com", "anything",
                         full=_mail("please share the checklist", files=()))
    assert not ok
    assert "no attachment" in why


def test_needs_full_is_true_only_when_the_rule_looks_inside():
    assert _rule(body_contains=["x"]).needs_full is True
    assert _rule().needs_full is False
