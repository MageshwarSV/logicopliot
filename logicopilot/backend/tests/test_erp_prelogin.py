"""A screen the ERP shows in front of its login form (Live IMPEX Pro maintenance notice, 8 Dec 2026)."""
from app.core import erp_explorer as ex

NOTICE = ("Live Impex Pro Maintenance Latest update is scheduled for Live Impex Pro. From December 09,2026 "
          "08:45 AM (IST) To December 09,2026 09:00 AM (IST) During this period user will not have the access "
          "to Live Impex Pro. Kindly bear with us to provide you a better experience. Continue Features "
          "Contact Us Terms of Use © Softlink Global Limited.")
NOTICE_BUTTONS = ["Continue", "Features", "Contact Us", "Terms of Use"]


class _Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def count(self):
        if self.sel == "input[type=password]":
            return 1 if self.page.form else 0
        return 1 if self.sel.startswith("[data-cargora-pre=") else 0

    def nth(self, _i):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return self.page.form

    def click(self):
        i = int(self.sel.split('"')[1])
        self.page.clicked.append(self.page.buttons[i])
        if self.page.buttons[i] == self.page.leads_on:
            self.page.form = True


class FakePage:
    def __init__(self, words, buttons, leads_on, form=False):
        self.words, self.buttons, self.leads_on, self.form = words, buttons, leads_on, form
        self.clicked: list[str] = []

    def locator(self, sel):
        return _Loc(self, sel)

    def inner_text(self, _sel, timeout=0):
        return self.words

    def evaluate(self, _js, *_a):
        return [] if self.form else list(self.buttons)

    def wait_for_timeout(self, _ms):
        pass

    def screenshot(self):
        return b"png"


def test_rule_picks_continue_on_the_maintenance_notice():
    assert ex.prelogin_choice(NOTICE, NOTICE_BUTTONS) == "Continue"


def test_rule_never_on_a_payment_screen():
    words = "Your licence has expired. Please renew to continue using the application."
    assert ex.prelogin_choice(words, ["Continue", "Renew now"]) is None
    assert not ex.prelogin_allowed(words, "Continue")


def test_ai_choice_is_held_to_the_hard_rule():
    assert ex.prelogin_allowed(NOTICE, "Continue")
    assert not ex.prelogin_allowed(NOTICE, "Pay now")
    assert not ex.prelogin_allowed(NOTICE, "Contact Us")       # not a lead-on button


def test_notice_is_passed_and_the_login_form_reached(monkeypatch):
    monkeypatch.setattr(ex.time, "sleep", lambda *_: None)
    page = FakePage(NOTICE, NOTICE_BUTTONS, leads_on="Continue")
    report: dict = {}
    assert ex._reach_login_form(page, report) == (True, "")
    assert page.clicked == ["Continue"] and report["before_login"][0]["by"] == "rule"


def test_unknown_screen_asks_the_ai(monkeypatch):
    clock = iter(range(0, 10_000, 4))
    monkeypatch.setattr(ex.time, "time", lambda: next(clock))
    monkeypatch.setattr(ex, "ai_prelogin_advice", lambda png, b: {"kind": "information_notice", "button": "Proceed to login", "reason": "a welcome page"})
    page = FakePage("Welcome to the new look", ["Proceed to login", "Help"], leads_on="Proceed to login")
    report: dict = {}
    assert ex._reach_login_form(page, report) == (True, "")
    assert page.clicked == ["Proceed to login"] and report["before_login"][0]["by"] == "ai"


def test_plain_login_page_needs_nothing():
    page = FakePage("Welcome! Forgot Password? Log In", ["Log In"], leads_on=None, form=True)
    assert ex._reach_login_form(page, None) == (True, "")
    assert page.clicked == []
