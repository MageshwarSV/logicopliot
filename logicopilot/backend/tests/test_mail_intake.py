"""Mail intake / auto-forward (app/core/mail_intake.py, app/api/v1/mail_intake.py).

The subjects below are real ones from 4S's airimport@ mailbox (Nov-Dec 2026): Nokia Air pre-alerts from
DHL, DSV, Kuehne+Nagel and CEVA, and the replies / checklist threads that must NOT reach Cargora.
"""
import pytest

from app.core import mail_intake as mi
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.mail_intake import MailIntakeLog, MailIntakeRule, MailIntakeSource
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

NEVER = ["RE:", "CHECKLIST FOR APPROVAL", "APPROVAL PENDING", "BOE COPY", "REVISED", "ADDRESS CONFIRMATION",
         "AUTOMATIC REPLY", "UNDELIVERABLE"]
NOKIA = mi.RuleView(id="r1", name="Nokia air", must_contain=["NOKIA"],
                    any_of=["PRE ALERT", "PRE-ALERT", "PREALERT", "PRE ADVICE"], never_if=NEVER,
                    senders_allowed=[], senders_blocked=["@4slogistics.com"], destination_email="cargora.airimport@x.com")
CEVA = mi.RuleView(id="r2", name="CEVA", must_contain=[], any_of=["//PRE-ALERT//"], never_if=NEVER,
                   senders_allowed=["@cevalogistics.com"], senders_blocked=[])

FORWARD = [
    ("panneer.selvam@dhl.com", "PRE-ALERT 09-12-2026 -- NEED CHECKLIST // TOP URGENT - NOKIA"),
    ("ops@dhl.com", "PRE ALERT_HB#K557756_SHPR:TE CONNECTIVITY HK LTD_CONS:NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD_"),
    ("x@dsv.com", "PRE ALERT // HAWB No : HEL0172433 // Shipper : Nokia Solutions and  Networks Oy // CNEE : NOKIA SOLU"),
    ("y@kuehne-nagel.com", "Pre Advice : MAWB: 160-17995213 / HAWB: 1078417951 / Wuhu Jinyi Machine Co., Ltd / Nokia Sol"),
    ("y@kuehne-nagel.com", "FW: IMPORT AWB PRE ALERT : 860069101710 NOKIA SOLUTIONS AND  NETWORKS"),
    ("y@kuehne-nagel.com", "FW: // PREALERT // MAWB No. 160-14596396 // HAWB No.HK208232645 // NOKIA"),
]
SKIP = [
    ("y@kuehne-nagel.com", "RE: [#TN#HK208232645#GEN] CHECKLIST FOR APPROVAL PREALERT // MAWB No. 160-14596396 NOKIA"),
    ("panneer.selvam@dhl.com", "RE: PRE-ALERT 10-11-2026 -- NEED CHECKLIST // TOP URGENT - NOKIA"),
    ("y@kuehne-nagel.com", "FW: Address confirmation Require Pre alert Nokia AWB# 6658983424"),
    ("x@dsv.com", "RE: SHARE REVISED PACKINGLIST: PRE ALERT // HAWB No : DFW0404244 // NOKIA"),
    ("ops@dhl.com", "Eway bill aai & ooc copy 08.12.2026"),
    ("juliet@4slogistics.com", "FW: PRE ALERT // HAWB No : FLD0006644 // CNEE : NOKIA"),
    ("varshini@cevalogistics.com", "RE: //PRE-ALERT//876-44401803//CN108294976//OTM-21396180//"),
]


@pytest.mark.parametrize("sender,subject", FORWARD)
def test_real_prealerts_are_forwarded(sender, subject):
    rule, why = mi.first_match([NOKIA, CEVA], sender, subject, set())
    assert rule is not None and rule.name == "Nokia air", why


@pytest.mark.parametrize("sender,subject", SKIP)
def test_replies_and_other_mail_are_not(sender, subject):
    rule, why = mi.first_match([NOKIA, CEVA], sender, subject, set())
    assert rule is None, f"{subject!r} wrongly matched {rule and rule.name}"


def test_ceva_rule_and_own_mailboxes():
    assert mi.first_match([NOKIA, CEVA], "v@cevalogistics.com", "//PRE-ALERT//160-19706245//HK208438119//OTM-21411358 //", set())[0].name == "CEVA"
    # a mail sent from one of Cargora's own mailboxes is never sent round again
    rule, why = mi.first_match([NOKIA], "cargora.airimport@x.com", "PRE-ALERT NOKIA", {"cargora.airimport@x.com"})
    assert rule is None and "Cargora mailbox" in why


# --------------------------------------------------------------------------- the check, with a fake IMAP

def _raw(uid, sender, subject, refs=""):
    ref = f"References: {refs}\r\n" if refs else ""
    return (f"From: Agent <{sender}>\r\nTo: airimport@4s.com\r\nSubject: {subject}\r\n"
            f"Message-ID: <m{uid}@agent>\r\n{ref}"
            f"Date: Tue, 09 Dec 2026 10:00:00 +0530\r\n\r\nbody {uid}\r\n").encode()


class FakeIMAP:
    """Just enough IMAP for check_source: a folder of UIDs; records anything that would change mail."""

    def __init__(self, mails: dict[int, tuple[str, str]], validity="77"):
        self.mails, self.validity = mails, validity
        self.readonly = None
        self.appended: list[bytes] = []
        self.changes: list[str] = []          # STORE / COPY / MOVE / EXPUNGE / DELETE - must stay empty

    def select(self, folder, readonly=False):
        self.readonly = readonly
        return "OK", [str(len(self.mails)).encode()]

    def response(self, code):
        return ("OK", [self.validity.encode()]) if code == "UIDVALIDITY" else ("OK", [None])

    def uid(self, cmd, *args):
        cmd = cmd.upper()
        if cmd == "SEARCH" and "HEADER" in args:             # Message-ID search in the Cargora mailbox
            mid = args[-1].encode()
            return "OK", [b" ".join(str(i + 1).encode() for i, r in enumerate(self.appended) if mid in r)]
        if cmd == "SEARCH":
            return "OK", [" ".join(str(u) for u in sorted(self.mails)).encode()]
        if cmd == "FETCH":
            uids, what = args[0], args[1]
            assert "PEEK" in what, "every fetch must PEEK so nothing is marked read"
            out = []
            for u in [int(x) for x in uids.split(",")]:
                if u in self.mails:
                    out.append((f"{u} (UID {u} BODY[] {{1}}".encode(), _raw(u, *self.mails[u])))
                    out.append(b")")
            return "OK", out
        self.changes.append(cmd)
        return "OK", []

    def append(self, folder, flags, date, raw):
        assert flags is None, "the copy must arrive unread"
        self.appended.append(raw)
        return "OK", [b"APPEND completed"]

    def logout(self):
        return "BYE", []


def _check(db, src, **kw):
    """One check, with every active rule of the mailbox approved as it stands (each rule needs its own approval)."""
    for r in db.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id, MailIntakeRule.active.is_(True)).all():
        if mi.rule_state(r) != "approved":
            mi.approve_rule(db, r, "test")
    return mi.check_source(db, src, **kw)


@pytest.fixture()
def setup(db_session):
    t = make_tenant(db_session, name="4S Logistics")
    box = ConnectedMailbox(provider="zoho", email="cargora.airimport@4s.com", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("x"), tenant_id=t.id)
    db_session.add(box)
    db_session.commit()
    src = MailIntakeSource(tenant_id=t.id, email="airimport@4s.com", provider="zoho", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("y"), mode="watch", folder="INBOX")
    db_session.add(src)
    db_session.commit()
    db_session.add(MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=box.id, name="Nokia air",
                                  must_contain=["NOKIA"], any_of=["PRE ALERT", "PRE-ALERT", "PREALERT", "PRE ADVICE"],
                                  never_if=NEVER, senders_allowed=[], senders_blocked=["@4slogistics.com"]))
    db_session.commit()
    return t, box, src


def test_first_check_starts_from_now_and_sends_nothing_old(db_session, setup):
    _, _, src = setup
    fake = FakeIMAP({1: FORWARD[0], 2: FORWARD[1]})
    res = _check(db_session, src, connect=lambda s: fake)
    assert res["started_at_uid"] == 2 and src.last_uid == 2
    assert fake.appended == [] and db_session.query(MailIntakeLog).count() == 0


def test_watch_logs_but_copies_nothing(db_session, setup):
    _, _, src = setup
    src.last_uid, src.uid_validity = 0, "77"
    db_session.commit()
    fake = FakeIMAP({1: FORWARD[0], 2: SKIP[0], 3: FORWARD[3]})
    res = _check(db_session, src, connect=lambda s: fake)
    assert (res["watch"], res["skipped"], res["forwarded"]) == (2, 1, 0)
    assert fake.appended == [] and fake.readonly is True and fake.changes == []
    assert src.last_uid == 3


def test_on_copies_matching_mail_unchanged_once(db_session, setup):
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()
    source, dest = FakeIMAP({1: FORWARD[0], 2: SKIP[1], 3: FORWARD[2]}), FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 2 and res["skipped"] == 1
    assert dest.appended[0] == _raw(1, *FORWARD[0])           # the original, byte for byte
    assert source.changes == [] and source.readonly is True    # the customer's mailbox untouched
    log = {x.uid: x for x in db_session.query(MailIntakeLog).all()}
    assert log[1].decision == "forwarded" and log[1].destination_email == "cargora.airimport@4s.com"
    assert log[2].decision == "skipped" and '"RE:"' in log[2].reason
    # the next check sends nothing again, even if the same mails are still there
    src.last_uid = 0
    db_session.commit()
    res2 = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res2["forwarded"] == 0 and len(dest.appended) == 2


def test_failed_copy_is_tried_again(db_session, setup):
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()

    class Broken(FakeIMAP):
        def append(self, *a):
            return "NO", [b"over quota"]

    source = FakeIMAP({1: FORWARD[0], 2: FORWARD[1]})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: Broken({}))
    assert res["errors"] == 1 and src.last_uid == 0 and "copy failed" in src.last_error
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 2 and src.last_error is None


class _Refuses(FakeIMAP):
    """A Cargora mailbox that says no to mail `bad`, and takes the rest."""

    def __init__(self, bad, answer):
        super().__init__({})
        self.bad, self.answer, self.tried = f"<m{bad}@agent>".encode(), answer, 0

    def append(self, folder, flags, date, raw):
        if self.bad in raw:
            self.tried += 1
            raise self.answer
        return super().append(folder, flags, date, raw)


def _on(db, src):
    mi._refused.clear()
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db.commit()


def test_a_mail_too_large_is_passed_over_and_the_next_ones_come_in(db_session, setup):
    import imaplib

    from app.core import support_alerts as sa

    _, _, src = setup
    _on(db_session, src)
    source = FakeIMAP({1: FORWARD[0], 2: FORWARD[1], 3: FORWARD[2]})
    dest = _Refuses(2, imaplib.IMAP4.error("APPEND command error: BAD [b'[TOOBIG] Message too large.']"))
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert (res["forwarded"], res["errors"], src.last_uid, src.last_error) == (2, 1, 3, None)
    row = db_session.query(MailIntakeLog).filter(MailIntakeLog.decision == "error").one()
    assert row.uid == 2 and "too large" in row.reason
    _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert dest.tried == 1                                                 # never tried again by itself
    mp = pytest.MonkeyPatch()
    mp.setattr(mi, "is_on", lambda db: True)
    try:
        [(key, text)] = sa._mail_alerts(db_session)
        assert key == f"mail_error:{row.id}" and "too large" in text and src.email in text
    finally:
        mp.undo()


def test_another_refusal_is_passed_over_after_three_checks_a_full_mailbox_never(db_session, setup):
    import imaplib

    _, _, src = setup
    source = FakeIMAP({1: FORWARD[0], 2: FORWARD[1]})
    for answer, forwarded_at_last in ((imaplib.IMAP4.error("BAD [invalid message]"), 1), (imaplib.IMAP4.error("NO [OVERQUOTA] mailbox full"), 0),
                                      (imaplib.IMAP4.error("NO mailbox size limit exceeded, quota"), 0),
                                      (imaplib.IMAP4.abort("socket error: EOF"), 1), (TimeoutError("timed out"), 1)):
        db_session.query(MailIntakeLog).delete()
        _on(db_session, src)
        dest = _Refuses(1, answer)
        for n in range(3):
            assert src.last_uid == 0
            res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
        assert res["forwarded"] == forwarded_at_last and src.last_uid == (2 if forwarded_at_last else 0), answer


def test_an_outage_never_passes_over_a_mail(db_session, setup):
    _, _, src = setup
    _on(db_session, src)
    source = FakeIMAP({1: FORWARD[0], 2: FORWARD[1]})
    dest, logins = _Refuses(1, TimeoutError("timed out")), []

    def connect_dest(b):                    # the mailbox takes the first login of a check, then does not answer
        logins.append(1)
        if len(logins) % 4 == 0:            # 3 checks, then the look whether it answers
            raise OSError("no route to host")
        return dest

    for _ in range(5):
        _check(db_session, src, connect=lambda s: source, connect_dest=connect_dest)
    assert src.last_uid == 0 and db_session.query(MailIntakeLog).count() == 0 and src.last_error


def test_a_mail_that_breaks_the_check_is_passed_over_after_three_checks(db_session, setup, monkeypatch):
    _, _, src = setup
    _on(db_session, src)
    for r in db_session.query(MailIntakeRule).all():
        mi.approve_rule(db_session, r, "test")
    source, dest, real, check = FakeIMAP({1: FORWARD[0], 2: FORWARD[1]}), FakeIMAP({}), mi.first_match, mi.check_source

    def breaks(rules, sender, subject, *a, **k):
        if subject == FORWARD[0][1]:
            raise ValueError("odd mail")
        return real(rules, sender, subject, *a, **k)

    monkeypatch.setattr(mi, "is_on", lambda db: True)
    monkeypatch.setattr(mi, "_tenant_filter", lambda: None)
    monkeypatch.setattr(mi, "first_match", breaks)
    monkeypatch.setattr(mi, "_login", lambda *a: source)
    monkeypatch.setattr(mi, "check_source", lambda db, s: check(db, s, connect=lambda s: source, connect_dest=lambda b: dest))
    for n in range(4):
        assert src.last_uid == (0 if n < 3 else 1)
        mi.run_all(db_session)
        if n < 2:
            assert "odd mail" in src.last_error
            src.last_check_at = None
            db_session.commit()
    assert src.last_uid == 2 and len(dest.appended) == 1 and src.last_error is None
    row = db_session.query(MailIntakeLog).filter(MailIntakeLog.decision == "error").one()
    assert row.uid == 1 and "odd mail" in row.reason


def test_a_mailbox_stuck_for_half_an_hour_is_told(db_session, setup, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.core import support_alerts as sa

    _, _, src = setup
    monkeypatch.setattr(mi, "is_on", lambda db: True)
    sa._failing_since.clear()
    src.mode, src.last_error = "on", "copy failed for 'X': over quota"
    db_session.commit()
    now = datetime.now(timezone.utc)
    assert sa._mail_alerts(db_session, now) == []
    [(key, text)] = sa._mail_alerts(db_session, now + timedelta(minutes=31))
    assert key == f"mail_stuck:{src.id}" and "over quota" in text
    src.last_error = None
    db_session.commit()
    assert sa._mail_alerts(db_session, now + timedelta(minutes=70)) == [] and not sa._failing_since


def test_paused_reads_nothing(db_session, setup):
    _, _, src = setup
    src.mode = "paused"
    db_session.commit()
    assert _check(db_session, src, connect=lambda s: pytest.fail("must not log in"))["looked"] == 0


# --------------------------------------------------------------------------- API

def test_api_super_admin_only_and_rules(client, db_session, setup, monkeypatch):
    t, box, src = setup
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    assert login(client, "sa@example.com").status_code == 200
    r = client.get("/api/v1/mail-intake/sources", params={"tenant_id": t.id})
    assert r.status_code == 200 and r.json()[0]["email"] == "airimport@4s.com" and "app_password" not in r.text
    # a rule with no words would copy everything - refused
    bad = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id, "name": "all"})
    assert bad.status_code == 400
    ok = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                        "name": "CEVA", "any_of": ["//PRE-ALERT//", " "],
                                                        "senders_allowed": ["@cevalogistics.com"]})
    assert ok.status_code == 201 and ok.json()["any_of"] == ["//PRE-ALERT//"]
    assert ok.json()["destination_email"] == "cargora.airimport@4s.com"
    assert len(client.get("/api/v1/mail-intake/rules", params={"source_id": src.id}).json()) == 2
    # mode switch: On needs an approval of today's rules
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"mode": "on"}).status_code == 409
    ap = client.post(f"/api/v1/mail-intake/sources/{src.id}/approve")
    assert ap.status_code == 200 and ap.json()["mode"] == "on" and ap.json()["approval"] == "approved"
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"mode": "loud"}).status_code == 422
    # Cargora's own mailbox cannot be a source
    monkeypatch.setattr("app.api.v1.users._detect_and_verify_mailbox", lambda e, p: ("zoho", "imap.zoho.in"))
    own = client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "email": "cargora.airimport@4s.com", "app_password": "x",
                                                           "shipment_type": "Air Import"})
    assert own.status_code == 400
    # the shipment type is asked for
    no_type = client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "email": "importdocs@4s.com", "app_password": "abcd efgh"})
    assert no_type.status_code == 422
    new = client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "email": "importdocs@4s.com", "app_password": "abcd efgh",
                                                           "shipment_type": "Air Import"})
    assert new.status_code == 201 and new.json()["mode"] == "watch" and new.json()["shipment_type"] == "Air Import"


def test_rules_forward_only_to_the_mailbox_of_the_sources_shipment_type(client, db_session, setup):
    """2026-12-12: one customer mailbox = one shipment type; a rule may only copy into the Cargora
    mailbox whose template has that shipment type, and the destinations list says which is which."""
    from app.models.template_group import TemplateGroup

    t, air_box, src = setup
    air = TemplateGroup(tenant_id=t.id, name="4S - Air Import", status="approved", mode="Air Import")
    sea = TemplateGroup(tenant_id=t.id, name="4S - Sea Export", status="approved", mode="Sea Export")
    db_session.add_all([air, sea])
    db_session.flush()
    air_box.group_id = air.id
    sea_box = ConnectedMailbox(provider="zoho", email="cargora.seaexport@4s.com", host="imap.zoho.in",
                               app_password_encrypted=encrypt_secret("x"), tenant_id=t.id, group_id=sea.id)
    bare_box = ConnectedMailbox(provider="zoho", email="cargora.other@4s.com", host="imap.zoho.in",
                                app_password_encrypted=encrypt_secret("x"), tenant_id=t.id)
    db_session.add_all([sea_box, bare_box])
    src.shipment_type = "Air Import"
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    assert login(client, "sa@example.com").status_code == 200

    dests = {d["email"]: d for d in client.get("/api/v1/mail-intake/destinations", params={"tenant_id": t.id}).json()}
    assert dests["cargora.seaexport@4s.com"]["shipment_type"] == "Sea Export"
    assert dests["cargora.airimport@4s.com"]["group_name"] == "4S - Air Import"
    assert dests["cargora.other@4s.com"]["shipment_type"] is None

    rule = {"source_id": src.id, "name": "Nokia", "any_of": ["PRE ALERT"]}
    wrong = client.post("/api/v1/mail-intake/rules", json={**rule, "destination_mailbox_id": sea_box.id})
    assert wrong.status_code == 400 and "Sea Export" in wrong.json()["detail"]
    assert client.post("/api/v1/mail-intake/rules", json={**rule, "destination_mailbox_id": bare_box.id}).status_code == 400
    assert client.post("/api/v1/mail-intake/rules", json={**rule, "destination_mailbox_id": air_box.id}).status_code == 201
    # the type cannot change while active rules forward to the old one
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"shipment_type": "Sea Export"}).status_code == 400
    db_session.expire_all()
    assert db_session.get(MailIntakeSource, src.id).shipment_type == "Air Import"


def test_api_refuses_other_roles(client, db_session, setup):
    from app.models.user import TENANT_ADMIN

    t, _, _ = setup
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@example.com")
    login(client, "ta@example.com")
    assert client.get("/api/v1/mail-intake/sources").status_code == 403


# --------------------------------------------------------------------------- master switch on the screen

def test_master_switch_off_reads_nothing_and_blocks_check_now(client, db_session, setup, monkeypatch):
    _, _, src = setup
    assert mi.is_on(db_session)                                   # on by default: nothing changes
    seen = []
    monkeypatch.setattr(mi, "check_source", lambda db, s, **k: seen.append(s.email) or {"looked": 0})
    mi.run_all(db_session)
    assert seen == ["airimport@4s.com"]

    make_user(db_session, role=SUPER_ADMIN, email="sa2@example.com", full_name="Asha")
    assert login(client, "sa2@example.com").status_code == 200
    r = client.put("/api/v1/mail-intake/switch", json={"on": False})
    assert r.status_code == 200 and r.json()["on"] is False and r.json()["changed_by"] == "Asha" and r.json()["changed_at"]
    db_session.expire_all()
    seen.clear()
    assert mi.run_all(db_session) == [] and seen == []            # off: no mailbox is read
    r = client.post(f"/api/v1/mail-intake/sources/{src.id}/check")
    assert r.status_code == 400 and "switched off" in r.json()["detail"]
    assert client.get("/api/v1/mail-intake/switch").json()["on"] is False
    assert client.put("/api/v1/mail-intake/switch", json={"on": True}).json()["on"] is True


def test_master_switch_super_admin_only(client, db_session, setup):
    from app.models.user import TENANT_ADMIN

    t, _, _ = setup
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-mi@example.com")
    assert login(client, ta.email).status_code == 200
    assert client.put("/api/v1/mail-intake/switch", json={"on": False}).status_code == 403


def test_each_mailbox_on_its_own_interval(client, db_session, setup, monkeypatch):
    from datetime import datetime, timedelta, timezone

    t, _, src = setup
    seen = []
    monkeypatch.setattr(mi, "check_source", lambda db, s, **k: seen.append(s.email) or {"looked": 0})
    src.check_every_minutes, src.last_uid = 10, 5          # already started (a new one is checked at once)
    src.last_check_at = datetime.now(timezone.utc) - timedelta(minutes=6)
    db_session.commit()
    mi.run_all(db_session)
    assert seen == []                                             # 6 of its 10 minutes: not yet
    src.last_check_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_session.commit()
    mi.run_all(db_session)
    assert seen == ["airimport@4s.com"]

    make_user(db_session, role=SUPER_ADMIN, email="sa3@example.com")
    assert login(client, "sa3@example.com").status_code == 200
    r = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"check_every_minutes": 5})
    assert r.status_code == 200 and r.json()["check_every_minutes"] == 5
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"check_every_minutes": 7}).status_code == 422
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"check_every_minutes": 0}).json()["check_every_minutes"] is None


# --------------------------------------------------------------------------- start date and time

class TimedIMAP(FakeIMAP):
    """FakeIMAP with an arrival time per UID (INTERNALDATE), for the start date and time."""

    def __init__(self, mails, arrived, **kw):
        super().__init__(mails, **kw)
        self.arrived = arrived            # {uid: datetime}

    def uid(self, cmd, *args):
        if cmd.upper() == "FETCH" and args[1] == "(UID INTERNALDATE)":
            import imaplib
            out = [f'{u} (UID {u} INTERNALDATE "{imaplib.Time2Internaldate(self.arrived[u].timestamp())[1:-1]}")'.encode()
                   for u in [int(x) for x in args[0].split(",")] if u in self.arrived]
            return "OK", out
        return super().uid(cmd, *args)


def test_start_from_copies_mail_from_that_moment_only(db_session, setup):
    from datetime import datetime, timedelta, timezone

    _, _, src = setup
    now = datetime.now(timezone.utc)
    src.mode, src.start_from = "on", now - timedelta(hours=2)
    db_session.commit()
    mails = {1: FORWARD[0], 2: FORWARD[1], 3: FORWARD[2]}
    arrived = {1: now - timedelta(hours=5), 2: now - timedelta(hours=1), 3: now - timedelta(minutes=10)}
    source, dest = TimedIMAP(mails, arrived), FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 2 and len(dest.appended) == 2           # 2 and 3; mail 1 is before the start
    assert src.last_uid == 3 and source.changes == []


def test_future_start_waits_and_moving_it_reads_again_once(client, db_session, setup, monkeypatch):
    from datetime import datetime, timedelta, timezone

    t, _, src = setup
    src.start_from = datetime.now(timezone.utc) + timedelta(hours=3)
    db_session.commit()
    seen = []
    monkeypatch.setattr(mi, "check_source", lambda db, s, **k: seen.append(s.email) or {"looked": 0})
    mi.run_all(db_session)
    assert seen == []                                                  # not started yet

    make_user(db_session, role=SUPER_ADMIN, email="sa4@example.com")
    assert login(client, "sa4@example.com").status_code == 200
    src.last_uid = 9
    db_session.commit()
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"start_from": past})
    assert r.status_code == 200 and r.json()["start_from"]
    db_session.expire_all()
    assert db_session.get(MailIntakeSource, src.id).last_uid is None   # reads again from the new start
    r = client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "email": "bad@4s.com", "app_password": "x", "mode": "nope"})
    assert r.status_code == 422



# --------------------------------------------------------------------------- approval, more filters, preview

def _on(db_session, src):
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()


def test_an_edited_rule_keeps_forwarding_on_its_approved_copy(client, db_session, setup):
    """20 Dec 2026: before, editing one rule put the whole mailbox back to Watch only until every rule was approved
    again. Now the edited rule forwards on its approved copy, the mailbox stays On, and only the edit waits."""
    t, box, src = setup
    make_user(db_session, role=SUPER_ADMIN, email="sa5@example.com", full_name="Asha")
    assert login(client, "sa5@example.com").status_code == 200
    summary = client.get(f"/api/v1/mail-intake/sources/{src.id}/approval").json()
    assert summary["state"] == "none" and summary["rules"][0]["approval"] == "new"
    assert summary["rules"][0]["destination_email"] == "cargora.airimport@4s.com"
    ap = client.post(f"/api/v1/mail-intake/sources/{src.id}/approve").json()
    assert (ap["mode"], ap["approval"], ap["approved_by"]) == ("on", "approved", "Asha")
    rule = db_session.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id).first()
    r = client.patch(f"/api/v1/mail-intake/rules/{rule.id}", json={"must_contain": ["NOKIA", "HAWB"]})
    assert r.json()["approval"] == "changed" and r.json()["approved_version"]["must_contain"] == ["NOKIA"]
    db_session.expire_all()
    s = db_session.get(MailIntakeSource, src.id)
    assert s.mode == "on" and mi.approval_state(db_session, s) == "waiting"
    s.last_uid, s.uid_validity = 0, "77"
    db_session.commit()
    source, dest = FakeIMAP({1: FORWARD[0]}), FakeIMAP({})       # no "HAWB" in it: the edit would skip it
    res = mi.check_source(db_session, s, connect=lambda x: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 1 and len(dest.appended) == 1     # the approved copy still forwards
    assert "the edit waiting for approval would not take this mail" in db_session.query(MailIntakeLog).one().reason
    ok = client.post(f"/api/v1/mail-intake/rules/{rule.id}/approve", json={})
    assert ok.status_code == 200 and ok.json()["rule_out"]["approval"] == "approved"
    assert ok.json()["source"]["approval"] == "approved"


def test_a_new_rule_waits_and_its_mails_are_forwarded_when_approved(client, db_session, setup, monkeypatch):
    """A new rule never stops the approved ones: its mails are logged "waiting", a reply to one is held as a
    repeat, and approving the rule forwards the waiting mails once."""
    t, box, src = setup
    _check(db_session, src, connect=lambda x: FakeIMAP({}))       # approves the Nokia rule
    _on(db_session, src)
    ceva = MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=box.id, name="CEVA",
                          must_contain=[], any_of=["//PRE-ALERT//"], never_if=[], senders_allowed=["@cevalogistics.com"],
                          senders_blocked=[])
    db_session.add(ceva)
    db_session.commit()
    ceva_mail = ("varshini@cevalogistics.com", "//PRE-ALERT//876-44401803//CN108294976//")
    source = FakeIMAP({1: FORWARD[0], 2: ceva_mail})
    dest = FakeIMAP({})
    res = mi.check_source(db_session, src, connect=lambda x: source, connect_dest=lambda b: dest)
    assert (res["forwarded"], res["waiting"]) == (1, 1) and len(dest.appended) == 1
    assert src.mode == "on"
    waiting = db_session.query(MailIntakeLog).filter(MailIntakeLog.decision == "waiting").one()
    assert waiting.rule_name == "CEVA" and "rule waiting for approval" in waiting.reason
    # a reply in that thread is the same shipment: held, so approving later forwards it once
    source.mails[3] = (ceva_mail[0], "RE: " + ceva_mail[1], "<m2@agent>")
    assert mi.check_source(db_session, src, connect=lambda x: source, connect_dest=lambda b: dest)["repeat"] == 1
    # approving it forwards the waiting mail, once
    out = mi.forward_waiting(db_session, src, ceva, "Asha", connect=lambda x: source, connect_dest=lambda b: dest)
    assert out["forwarded"] == 1 and out["left"] == 0 and dest.appended[-1] == _raw(2, *ceva_mail)
    db_session.refresh(waiting)
    assert waiting.decision == "forwarded" and "approved by Asha" in waiting.reason
    assert source.changes == []


def test_approving_without_the_waiting_mails_and_switching_off_send_nothing(client, db_session, setup):
    t, box, src = setup
    _check(db_session, src, connect=lambda x: FakeIMAP({}))
    _on(db_session, src)
    make_user(db_session, role=SUPER_ADMIN, email="sa6@example.com", full_name="Ravi")
    assert login(client, "sa6@example.com").status_code == 200
    rid = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                         "name": "CEVA", "any_of": ["//PRE-ALERT//"]}).json()["id"]
    db_session.expire_all()
    assert db_session.get(MailIntakeSource, src.id).mode == "on"            # adding a rule never stops the mailbox
    s = db_session.get(MailIntakeSource, src.id)
    source = FakeIMAP({1: ("a@cevalogistics.com", "//PRE-ALERT//1//"), 2: ("b@cevalogistics.com", "//PRE-ALERT//2//")})
    mi.check_source(db_session, s, connect=lambda x: source, connect_dest=lambda b: FakeIMAP({}))
    assert client.get("/api/v1/mail-intake/sources", params={"tenant_id": t.id}).json()[0]["waiting_mails"] == 2
    r = client.post(f"/api/v1/mail-intake/rules/{rid}/approve", json={"forward_waiting": False}).json()
    assert r["discarded"] == 2 and r["forwarded"] == 0
    assert {x.decision for x in db_session.query(MailIntakeLog).all()} == {"skipped"}
    # a rule switched off forwards nothing and its waiting mails are not sent
    rid2 = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                          "name": "DSV", "any_of": ["ARRIVAL NOTICE"]}).json()["id"]
    s.last_uid = 2
    source.mails[3] = ("x@dsv.com", "ARRIVAL NOTICE 3")
    db_session.commit()
    mi.check_source(db_session, s, connect=lambda x: source, connect_dest=lambda b: FakeIMAP({}))
    assert client.patch(f"/api/v1/mail-intake/rules/{rid2}", json={"active": False}).json()["approval"] == "off"
    assert db_session.query(MailIntakeLog).filter(MailIntakeLog.decision == "waiting").count() == 0


def test_a_rule_saved_with_an_empty_word_list_still_shows(client, db_session, setup):
    """19 Dec 2026: one rule with must_contain null broke the Filters and Approval screens of kamatchi@."""
    t, box, src = setup
    rule = db_session.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id).first()
    rule.must_contain = None
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa7@example.com")
    assert login(client, "sa7@example.com").status_code == 200
    r = client.get("/api/v1/mail-intake/rules", params={"source_id": src.id})
    assert r.status_code == 200 and r.json()[0]["must_contain"] == []
    assert client.get(f"/api/v1/mail-intake/sources/{src.id}/approval").status_code == 200


def test_body_and_attachment_conditions():
    raw = (b"From: a@agent.com\r\nTo: airimport@4s.com\r\nSubject: NOKIA PRE ALERT\r\nMIME-Version: 1.0\r\n"
           b"Content-Type: multipart/mixed; boundary=X\r\n\r\n--X\r\nContent-Type: text/plain\r\n\r\nPlease find HAWB 123\r\n"
           b"--X\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"Invoice 77.pdf\"\r\n\r\n%PDF\r\n--X--\r\n")
    parts = mi.mail_parts(raw)
    assert "HAWB 123" in parts["body"] and parts["files"] == [("invoice 77.pdf", "pdf")]

    class R:
        name, must_contain, any_of, never_if, senders_allowed, senders_blocked = "r", ["NOKIA"], [], [], [], []
        to_contains, body_contains, has_attachment = ["airimport@"], ["hawb"], True
        attachment_name_contains, attachment_types = ["invoice"], ["pdf"]
    rule = mi.rule_view(R())
    ok, _ = mi.check_rule(rule, "a@agent.com", "NOKIA PRE ALERT", ["airimport@4s.com"], lambda: parts)
    assert ok
    R.attachment_types = ["excel"]
    ok, why = mi.check_rule(mi.rule_view(R()), "a@agent.com", "NOKIA PRE ALERT", ["airimport@4s.com"], lambda: parts)
    assert not ok and "type" in why
    # a subject that already fails never reads the whole mail
    read = []
    ok, _ = mi.check_rule(mi.rule_view(R()), "a@agent.com", "HELLO", [], lambda: read.append(1) or parts)
    assert not ok and read == []


def test_preview_lists_every_matching_mail(db_session, setup):
    _, _, src = setup
    fake = FakeIMAP({1: FORWARD[0], 2: SKIP[0], 3: FORWARD[1]})
    res = mi.test_source(db_session, src, days=7, connect=lambda s: fake)
    assert res["would_forward"] == 2 and len(res["matches"]) == 2
    assert res["matches"][0]["destination"] == "cargora.airimport@4s.com" and res["matches"][0]["rule"] == "Nokia air"


def test_recheck_from_judges_skipped_mails_again_but_never_copies_twice(db_session, setup):
    from datetime import datetime, timedelta, timezone

    _, _, src = setup
    now = datetime.now(timezone.utc)
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()
    mails = {1: FORWARD[0], 2: ("ops@4slogistics.com", "FW: PRE ALERT // FXC/ AIR EXW REQUEST/ SGN- MAA")}
    arrived = {1: now - timedelta(minutes=30), 2: now - timedelta(minutes=20)}
    source, dest = TimedIMAP(mails, arrived), FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 1 and res["skipped"] == 1                    # the FXC forward is skipped (own domain)
    # a rule for it is added, then a re-check from before both mails
    rule = db_session.query(MailIntakeRule).first()
    db_session.add(MailIntakeRule(tenant_id=src.tenant_id, source_id=src.id, destination_mailbox_id=rule.destination_mailbox_id,
                                  name="FW pre-alerts", must_contain=["FW"], any_of=["PRE ALERT"], never_if=["RE:"],
                                  senders_allowed=["@4slogistics.com"], senders_blocked=[], priority=200))
    db_session.commit()
    assert mi.recheck_from(db_session, src, now - timedelta(hours=1)) == 1   # the skipped decision is cleared
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 1 and len(dest.appended) == 2                 # FXC now copied; Nokia not copied again


def test_copy_that_timed_out_but_arrived_is_not_copied_twice(db_session, setup):
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()

    class SlowArrives(FakeIMAP):                    # the copy lands, but the answer never comes back in time
        def append(self, folder, flags, date, raw):
            self.appended.append(raw)
            raise TimeoutError("The read operation timed out")

    source, dest = FakeIMAP({1: FORWARD[0]}), SlowArrives({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["errors"] == 1 and len(dest.appended) == 1
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 1 and len(dest.appended) == 1               # found there, not copied again
    log = db_session.query(MailIntakeLog).one()
    assert log.decision == "forwarded" and "already in the Cargora mailbox" in log.reason


def test_log_period_and_forward_to_in_list(client, db_session, setup):
    from datetime import datetime, timedelta, timezone

    t, box, src = setup
    now = datetime.now(timezone.utc)
    for i, ago in enumerate((1, 30)):                          # one an hour ago, one 30 hours ago
        db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id=f"<p{i}@x>", decision="skipped",
                                     subject=f"mail {i}", created_at=now - timedelta(hours=ago)))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa2@example.com")
    assert login(client, "sa2@example.com").status_code == 200
    h = {}
    since = (now - timedelta(hours=24)).isoformat()
    got = client.get("/api/v1/mail-intake/log", params={"source_id": src.id, "since": since}, headers=h).json()
    assert [x["subject"] for x in got] == ["mail 0"]
    got = client.get("/api/v1/mail-intake/log", params={"source_id": src.id, "until": since}, headers=h).json()
    assert [x["subject"] for x in got] == ["mail 1"]
    lst = client.get("/api/v1/mail-intake/sources", headers=h).json()
    assert lst[0]["forward_to"] == [box.email]


def test_a_mailbox_has_a_name_set_when_added_and_changed_later(client, db_session, setup, monkeypatch):
    t, box, src = setup
    make_user(db_session, role=SUPER_ADMIN, email="sa-name@example.com")
    assert login(client, "sa-name@example.com").status_code == 200
    assert client.get("/api/v1/mail-intake/sources", params={"tenant_id": t.id}).json()[0]["name"] == ""   # older ones: none
    monkeypatch.setattr("app.api.v1.users._detect_and_verify_mailbox", lambda e, p: ("zoho", "imap.zoho.in"))
    new = client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "name": "  Nokia   Sea pre-alerts ",
                                                           "email": "imp1@4s.com", "app_password": "abcd efgh",
                                                           "shipment_type": "Sea Import"})
    assert new.status_code == 201 and new.json()["name"] == "Nokia Sea pre-alerts"
    sid = new.json()["id"]
    r = client.patch(f"/api/v1/mail-intake/sources/{sid}", json={"name": "Sea Import - all clients"})
    assert r.status_code == 200 and r.json()["name"] == "Sea Import - all clients" and r.json()["mode"] == "watch"
    # renaming an approved, live mailbox leaves it approved and on (the approval covers the rules only)
    client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                   "name": "CEVA", "any_of": ["//PRE-ALERT//"]})
    assert client.post(f"/api/v1/mail-intake/sources/{src.id}/approve").json()["approval"] == "approved"
    r = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"name": "Air Import pre-alerts"})
    assert (r.json()["name"], r.json()["mode"], r.json()["approval"]) == ("Air Import pre-alerts", "on", "approved")
    assert client.patch(f"/api/v1/mail-intake/sources/{sid}", json={"name": ""}).json()["name"] == ""
# ------------------------------------------------------- one pre-alert thread makes one job

def _allow_replies(db_session, src):
    """Drop "RE:" from this source's rules, the way 4S air cargo needs it: there the agent's
    first mail goes to someone else and 4S is only added on the reply, so blocking replies
    throws away two thirds of the real pre-alerts. That is exactly when the thread guard has
    to carry the weight."""
    for r in db_session.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id).all():
        r.never_if = [w for w in r.never_if if w.strip().upper() != "RE:"]


def test_a_reply_to_a_forwarded_prealert_is_not_a_second_job(db_session, setup):
    """A pre-alert thread runs for days and every reply in it matches the same rule. Without
    this, 4S air cargo's 163 shipments over 60 days arrived as 379 mails - and Cargora's own
    duplicate check could hold only 16 of the 216 repeats, because those subjects carry no
    house-bill number for it to read."""
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    _allow_replies(db_session, src)      # as on 4S air cargo, where the original went elsewhere
    db_session.commit()
    sender, subject = FORWARD[0]
    source = FakeIMAP({1: (sender, subject),
                       2: (sender, "RE: " + subject, "<m1@agent>"),
                       3: (sender, "RE: " + subject, "<m1@agent> <m2@agent>")})
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)

    assert (res["forwarded"], res["repeat"]) == (1, 2)
    assert len(dest.appended) == 1                       # one shipment, one job
    log = {x.uid: x for x in db_session.query(MailIntakeLog).all()}
    assert log[1].decision == "forwarded"
    assert log[2].decision == "repeat" and log[3].decision == "repeat"
    assert "already sent for this shipment" in log[2].reason


def test_a_new_prealert_sent_inside_an_old_thread_is_a_new_job(db_session, setup):
    """15 Dec 2026: agents also send NEW pre-alerts as replies in an old thread - DHL sends each
    day's Nokia pre-alert in one thread, Kuehne + Nagel every new ocean BL. Their References name
    a mail already sent, but the subject carries a new date / BL: a new shipment, so it is copied.
    Only a reply that keeps the sent mail's subject (RE: / FW: aside) is the same shipment."""
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    _allow_replies(db_session, src)
    db_session.commit()
    sender, day1 = FORWARD[0]                            # PRE-ALERT 09-12-2026 -- ... - NOKIA
    day2 = day1.replace("09-12-2026", "10-12-2026")
    source = FakeIMAP({1: (sender, day1),
                       2: (sender, day2, "<m1@agent>"),                     # next day's, same thread
                       3: (sender, "RE: " + day2, "<m1@agent> <m2@agent>"),  # a reply to it
                       4: (sender, "Re:  fw: " + day1, "<m1@agent>")})       # a reply to day 1
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)

    log = {x.uid: x.decision for x in db_session.query(MailIntakeLog).all()}
    assert log == {1: "forwarded", 2: "forwarded", 3: "repeat", 4: "repeat"}
    assert (res["forwarded"], res["repeat"]) == (2, 2) and len(dest.appended) == 2


def test_thread_subject_drops_reply_prefixes_only():
    assert mi._thread_subject("RE: Fw:  PRE ALERT //  BL 1") == "PRE ALERT // BL 1"
    assert mi._thread_subject("AW[2]: SV： pre-alert for X") == "PRE-ALERT FOR X"
    assert mi._thread_subject("PRE ALERT RE: BL 1") == "PRE ALERT RE: BL 1"


def test_a_fresh_prealert_is_never_held_however_alike_the_subject(db_session, setup):
    """The subject is deliberately not what identifies a shipment: at 4S six different Nokia
    pre-alerts share their first 60 characters, so matching on it would collapse six real jobs
    into one. Only a mail that SAYS it is answering one we sent is held."""
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()
    sender, subject = FORWARD[0]
    source = FakeIMAP({1: (sender, subject), 2: (sender, subject), 3: (sender, subject)})
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)

    assert (res["forwarded"], res["repeat"]) == (3, 0)
    assert len(dest.appended) == 3


def test_a_watch_mailbox_previews_the_same_holding(db_session, setup):
    """Watch has to show what On would do. It asks the question of what it WOULD have sent, so
    the log does not advertise repeats it would never make."""
    _, _, src = setup
    src.last_uid, src.uid_validity = 0, "77"            # mode stays "watch"
    _allow_replies(db_session, src)
    db_session.commit()
    sender, subject = FORWARD[0]
    source = FakeIMAP({1: (sender, subject), 2: (sender, "RE: " + subject, "<m1@agent>")})
    res = _check(db_session, src, connect=lambda s: source)

    assert (res["watch"], res["repeat"], res["forwarded"]) == (1, 1, 0)
    assert source.appended == []


def test_a_mailbox_with_several_kinds_forwards_each_rule_to_its_own_mailbox(client, db_session, setup):
    """2026-12-14 (jose@): a customer mailbox that gets Air Import and Sea Import pre-alerts - type "Several",
    each rule names its Cargora mailbox; the sea rule first, then air; a mailbox with no template is refused."""
    from app.core import mail_intake as mi
    from app.models.template_group import TemplateGroup

    t, air_box, src = setup
    air = TemplateGroup(tenant_id=t.id, name="4S - Air Import", status="approved", mode="Air Import")
    sea = TemplateGroup(tenant_id=t.id, name="4S - Sea Import", status="approved", mode="Sea Import")
    db_session.add_all([air, sea])
    db_session.flush()
    air_box.group_id = air.id
    sea_box = ConnectedMailbox(provider="zoho", email="cargora.seaimport@4s.com", host="imap.zoho.in",
                               app_password_encrypted=encrypt_secret("x"), tenant_id=t.id, group_id=sea.id)
    bare_box = ConnectedMailbox(provider="zoho", email="cargora.other@4s.com", host="imap.zoho.in",
                                app_password_encrypted=encrypt_secret("x"), tenant_id=t.id)
    jose = MailIntakeSource(tenant_id=t.id, email="jose@4s.com", provider="zoho", host="imap.zoho.in",
                            app_password_encrypted=encrypt_secret("y"), mode="watch", folder="INBOX",
                            shipment_type="Air Import")
    db_session.add_all([sea_box, bare_box, jose])
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-several@example.com")
    assert login(client, "sa-several@example.com").status_code == 200

    sea_rule = {"source_id": jose.id, "name": "Sea pre-alerts", "priority": 10, "must_contain": ["ALERT"],
                "any_of": ["LCL", "FCL", "HBL", "MBL", "B/L"], "never_if": ["RE:", "CHECKLIST"]}
    # as Air Import, a rule into the Sea Import mailbox is refused ...
    assert client.post("/api/v1/mail-intake/rules", json={**sea_rule, "destination_mailbox_id": sea_box.id}).status_code == 400
    # ... as Several it is allowed, and so is the air one; a mailbox with no template still is not
    r = client.patch(f"/api/v1/mail-intake/sources/{jose.id}", json={"shipment_type": "Several"})
    assert r.status_code == 200 and r.json()["shipment_type"] == "Several"
    assert client.post("/api/v1/mail-intake/rules", json={**sea_rule, "destination_mailbox_id": sea_box.id}).status_code == 201
    air_rule = {"source_id": jose.id, "name": "Air pre-alerts", "priority": 20, "destination_mailbox_id": air_box.id,
                "any_of": ["ALERT", "SHIPMENT NOTIFICATION", "AIR WAYBILL"], "never_if": ["RE:", "CHECKLIST", "LCL", "FCL"]}
    assert client.post("/api/v1/mail-intake/rules", json=air_rule).status_code == 201
    assert client.post("/api/v1/mail-intake/rules", json={**air_rule, "destination_mailbox_id": bare_box.id}).status_code == 400
    assert client.post("/api/v1/mail-intake/sources", json={"tenant_id": t.id, "email": "x@4s.com", "app_password": "x",
                                                            "shipment_type": "Everything"}).status_code == 422

    db_session.expire_all()
    rules = mi._rules_for(db_session, db_session.get(MailIntakeSource, jose.id))
    where = lambda subj: (mi.first_match(rules, "ops@expeditors.com", subj, set())[0] or type("x", (), {"name": None})).name  # noqa: E731
    assert where("Pre-Alert | 612674785 / PGUBLR01034 / BLR // Herman Miller // 55 KGS // LCL") == "Sea pre-alerts"
    assert where("Pre-Alert | HAWB - 4052852329 | Joscotec Engineering") == "Air pre-alerts"
    assert where("Pre-Alert: Juniper Networks Sol //45T0531848") == "Air pre-alerts"
    assert where("RE: Pre-Alert | HAWB - 4052852329 | Joscotec Engineering") is None
    assert where("CHECKLIST // Pre alert // ALLISON TRANSMISSIONS - EOU // HBL #610929169") is None


# ------------------------------------- a rule whose agent sends every new pre-alert inside one thread

from datetime import datetime, timedelta, timezone  # noqa: E402

# _raw() dates every test mail Tue, 09 Dec 2026 10:00 +0530
MAIL_DATE = datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)
DHL_DAILY = "PRE-ALERT 16-12-2026 -- NEED CHECKLIST // TOP URGENT - NOKIA"


def _dhl_thread(db_session, src, *, switched_on_at):
    """Jagan's mailbox, 16-17 Dec 2026: DHL sends each day's Nokia pre-alert inside one thread, with the
    same subject every time (17 Dec still said 16-12-2026), each mail carrying new AWBs."""
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    rule = db_session.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id).first()
    rule.each_mail_new_from = switched_on_at
    db_session.commit()
    return FakeIMAP({1: ("panneerselvam.v@dhl.com", DHL_DAILY),
                     2: ("panneerselvam.v@dhl.com", DHL_DAILY, "<m1@agent>"),
                     3: ("panneerselvam.v@dhl.com", DHL_DAILY, "<m1@agent> <m2@agent>")})


def test_switch_on_every_mail_in_the_thread_is_a_new_prealert(db_session, setup):
    """17 Dec 2026: DHL's 08:00 mail was held as a repeat and the team forwarded it by hand at 12:24.
    With the switch on for the rule, each mail in the thread is copied the moment it arrives."""
    _, _, src = setup
    source = _dhl_thread(db_session, src, switched_on_at=MAIL_DATE - timedelta(hours=1))
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)

    assert (res["forwarded"], res["repeat"]) == (3, 0) and len(dest.appended) == 3
    log = {x.uid: x for x in db_session.query(MailIntakeLog).all()}
    assert "takes every mail in it as a new pre-alert" in log[2].reason


def test_switch_off_holds_them_as_before(db_session, setup):
    _, _, src = setup
    source = _dhl_thread(db_session, src, switched_on_at=None)
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert (res["forwarded"], res["repeat"]) == (1, 2)


def test_mail_from_before_the_switch_is_never_sent(db_session, setup):
    """Only NEW mail: the held mails from before the switch were already forwarded by hand - a mail dated
    before the moment it was switched on stays held, even when it is read again."""
    _, _, src = setup
    source = _dhl_thread(db_session, src, switched_on_at=MAIL_DATE + timedelta(minutes=1))
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert (res["forwarded"], res["repeat"]) == (1, 2) and len(dest.appended) == 1


def test_held_repeats_are_not_sent_by_a_recheck_after_the_switch(db_session, setup):
    """"Re-check from" re-judges skipped / watch / error mails only: a mail logged as a repeat keeps its row,
    so switching the rule on later never sends the old held mails."""
    _, _, src = setup
    plain = _dhl_thread(db_session, src, switched_on_at=None)
    now = datetime.now(timezone.utc)
    source = TimedIMAP(plain.mails, {1: now - timedelta(minutes=30), 2: now - timedelta(minutes=20),
                                     3: now - timedelta(minutes=10)})
    dest = FakeIMAP({})
    assert _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)["repeat"] == 2
    rule = db_session.query(MailIntakeRule).filter(MailIntakeRule.source_id == src.id).first()
    rule.each_mail_new_from = MAIL_DATE - timedelta(days=1)          # switched on, dated before those mails
    db_session.commit()
    assert mi.recheck_from(db_session, src, now - timedelta(hours=1)) == 0
    res = _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    assert res["forwarded"] == 0 and len(dest.appended) == 1


def test_only_the_rule_with_the_switch_is_affected(db_session, setup):
    """Jagan's other rules keep holding repeats: K+N's "FW:" copy of a pre-alert already sent stays held."""
    t, box, src = setup
    db_session.add(MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=box.id, priority=5,
                                  name="DHL - Nokia daily pre-alert", must_contain=["NEED CHECKLIST", "NOKIA"],
                                  any_of=["PRE-ALERT"], never_if=NEVER, senders_allowed=["@dhl.com"], senders_blocked=[],
                                  each_mail_new_from=MAIL_DATE - timedelta(hours=1)))
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    db_session.commit()
    kn = "PRE ALERT // HAWB No : HEL0174184 // Shipper : Nokia Solutions and Networks Oy"
    source = FakeIMAP({1: ("panneerselvam.v@dhl.com", DHL_DAILY),
                       2: ("panneerselvam.v@dhl.com", DHL_DAILY, "<m1@agent>"),
                       3: ("madavan@kuehne-nagel.com", kn),
                       4: ("madavan@kuehne-nagel.com", "FW: " + kn, "<m3@agent>")})
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: source, connect_dest=lambda b: dest)
    log = {x.uid: x.decision for x in db_session.query(MailIntakeLog).all()}
    assert log == {1: "forwarded", 2: "forwarded", 3: "forwarded", 4: "repeat"}


def test_a_date_that_cannot_be_read_is_held_as_before():
    rule = mi.RuleView(id="r", name="x", must_contain=[], any_of=["A"], never_if=[], senders_allowed=[],
                       senders_blocked=[], each_mail_new_from=MAIL_DATE)
    assert mi.new_in_thread(rule, "Tue, 09 Dec 2026 10:00:00 +0530") is True
    assert mi.new_in_thread(rule, "Mon, 08 Dec 2026 10:00:00 +0530") is False
    assert mi.new_in_thread(rule, "") is False and mi.new_in_thread(rule, "not a date") is False
    off = mi.RuleView(id="r", name="x", must_contain=[], any_of=["A"], never_if=[], senders_allowed=[], senders_blocked=[])
    assert mi.new_in_thread(off, "Tue, 09 Dec 2026 10:00:00 +0530") is False


def test_api_switch_keeps_its_first_moment_and_needs_approval_again(client, db_session, setup):
    t, box, src = setup
    make_user(db_session, role=SUPER_ADMIN, email="sa9@example.com")
    assert login(client, "sa9@example.com").status_code == 200
    assert client.post(f"/api/v1/mail-intake/sources/{src.id}/approve").status_code == 200
    r = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                       "name": "DHL - Nokia daily pre-alert", "any_of": ["NEED CHECKLIST"],
                                                       "senders_allowed": ["@dhl.com"], "each_mail_new": True})
    assert r.status_code == 201 and r.json()["each_mail_new_from"]
    first = r.json()["each_mail_new_from"]
    db_session.expire_all()
    assert db_session.get(MailIntakeSource, src.id).mode == "on"             # a new rule never stops the mailbox
    assert r.json()["approval"] == "new"                                     # it waits for its own approval
    again = client.patch(f"/api/v1/mail-intake/rules/{r.json()['id']}", json={"each_mail_new": True, "priority": 5})
    assert again.json()["each_mail_new_from"] == first                       # saving again keeps the moment
    off = client.patch(f"/api/v1/mail-intake/rules/{r.json()['id']}", json={"each_mail_new": False})
    assert off.json()["each_mail_new_from"] is None
    plain = client.post("/api/v1/mail-intake/rules", json={"source_id": src.id, "destination_mailbox_id": box.id,
                                                           "name": "other", "any_of": ["PRE ALERT"]})
    assert plain.json()["each_mail_new_from"] is None                        # off unless asked
