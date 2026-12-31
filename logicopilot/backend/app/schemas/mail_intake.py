"""Super Admin > Mail intake (app/api/v1/mail_intake.py). The app password goes in, never comes out."""
from datetime import datetime

from pydantic import BaseModel, EmailStr, field_validator

from app.models.mail_intake import INTAKE_MODES, SHIPMENT_TYPES


def _shipment_type(v):
    from app.models.mail_intake import SEVERAL

    if v is not None and v not in SHIPMENT_TYPES and v != SEVERAL:
        raise ValueError(f"shipment type must be one of {SHIPMENT_TYPES} or {SEVERAL}")
    return v


def _clean_list(v):
    return [str(x).strip() for x in (v or []) if str(x).strip()]


class IntakeSourceOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    tenant_id: str
    tenant_name: str | None = None
    name: str = ""
    email: str
    provider: str
    folder: str
    shipment_type: str | None = None
    mode: str
    last_check_at: datetime | None
    check_every_minutes: int | None = None
    start_from: datetime | None = None
    approved_at: datetime | None = None
    approved_by: str = ""
    approval: str = "none"           # approved | waiting | none (app/core/mail_intake.approval_state)
    rules_waiting: int = 0           # active rules new or edited and not approved yet
    waiting_mails: int = 0           # mails those rules would have forwarded (approving them can forward these)
    shipment_check: str = "off"      # off / watch / on (app/core/shipment_check.py)
    possible_misses_today: int = 0   # skipped mails of the last 24 h naming a number Cargora has not seen
    ai_check: str = "off"            # off / watch / on (app/core/mail_ai.py)
    shipment_check_from: datetime | None = None   # each check works on mail that arrived from this moment; None = all
    ai_check_from: datetime | None = None
    reply_needs_invoice: bool = False   # a reply about a shipment with no job needs a file named as an invoice
    ignore_list: list[str] = []      # subject words / senders (with "@") never sent on - checked first
    ai_today: dict = {}              # AI answers of the last 24 h: {"yes": n, "no": n, "unsure": n}
    suggestions_open: int = 0        # suggested rules waiting for a person
    last_forward_at: datetime | None
    last_error: str | None
    last_test: dict | None = None
    rules: int = 0
    forwarded_today: int = 0
    watch_today: int = 0
    forward_to: list[str] = []       # the Cargora mailboxes its active rules copy into (the list table)


def clean_ignore_list(v):
    """Trimmed, no blanks or repeats, at most 100 entries. A subject word must have 4+ letters or digits (a short
    one like "RE" or "AWB" would stop real pre-alerts); a sender needs "@" and something around it."""
    if v is None:
        return None
    out: list[str] = []
    for raw in v:
        e = " ".join(str(raw or "").split())[:120]
        if not e:
            continue
        if " + " in e:
            words, _, who = e.partition(" + ")
            if "@" not in who or len(who.replace("@", "").strip()) < 4 or sum(ch.isalnum() for ch in words) < 4:
                raise ValueError(f'"{e}" - write it as WORDS + @domain.com, with at least 4 letters before the +')
            e = f"{words.strip().upper()} + {who.strip().lower()}"
        elif "@" in e:
            if len(e.replace("@", "").strip()) < 4:
                raise ValueError(f'"{e}" is too short for a sender - give the address or "@domain.com"')
            e = e.lower()
        else:
            if sum(ch.isalnum() for ch in e) < 4:
                raise ValueError(f'"{e}" is too short - a word on the ignore list needs at least 4 letters')
            e = e.upper()
        if e not in out:
            out.append(e)
    if len(out) > 100:
        raise ValueError("at most 100 entries on the ignore list")
    return out


class IgnoreTestIn(BaseModel):
    ignore_list: list[str]
    days: int = 30

    @field_validator("ignore_list")
    @classmethod
    def _ignore(cls, v):
        return clean_ignore_list(v)


class IntakeSourceIn(BaseModel):
    tenant_id: str
    name: str = ""                    # optional; shown above the mailbox address
    email: EmailStr
    app_password: str
    provider: str | None = None       # omitted = detect (Zoho every region, Gmail)
    shipment_type: str                # Air Import | Air Export | Sea Import | Sea Export
    mode: str = "watch"               # watch | on | paused
    check_every_minutes: int | None = None
    start_from: datetime | None = None    # None = from the first check

    @field_validator("shipment_type")
    @classmethod
    def _st(cls, v):
        return _shipment_type(v)

    @field_validator("mode")
    @classmethod
    def _mode(cls, v):
        if v not in INTAKE_MODES:
            raise ValueError(f"mode must be one of {INTAKE_MODES}")
        return v

    @field_validator("check_every_minutes")
    @classmethod
    def _every(cls, v):
        from app.models.mail_intake import CHECK_EVERY_CHOICES

        if v is not None and v != 0 and v not in CHECK_EVERY_CHOICES:
            raise ValueError(f"check every must be one of {CHECK_EVERY_CHOICES} minutes")
        return v


class IntakeSourceUpdate(BaseModel):
    name: str | None = None           # "" = no name
    mode: str | None = None
    app_password: str | None = None   # replace it (re-tested before saving)
    check_every_minutes: int | None = None   # one of CHECK_EVERY_CHOICES; 0 = back to the server's default
    start_from: datetime | None = None       # read from this moment (again); send null-like via clear_start
    clear_start: bool = False                # true = no start time (from the next check on)
    shipment_check: str | None = None        # off / watch / on
    ai_check: str | None = None              # off / watch / on
    checks_from: datetime | None = None      # with a check switched on: from when it works; omitted = from now
    reply_needs_invoice: bool | None = None
    ignore_list: list[str] | None = None     # replace the ignore list (subject words / senders with "@")
    shipment_type: str | None = None         # change it (the active rules must already fit the new type)

    @field_validator("shipment_type")
    @classmethod
    def _st(cls, v):
        return _shipment_type(v)

    @field_validator("check_every_minutes")
    @classmethod
    def _every(cls, v):
        from app.models.mail_intake import CHECK_EVERY_CHOICES

        if v is not None and v != 0 and v not in CHECK_EVERY_CHOICES:
            raise ValueError(f"check every must be one of {CHECK_EVERY_CHOICES} minutes")
        return v

    @field_validator("ignore_list")
    @classmethod
    def _ignore(cls, v):
        return clean_ignore_list(v)

    @field_validator("ai_check")
    @classmethod
    def _ai_check(cls, v):
        from app.core.mail_ai import MODES

        if v is not None and v not in MODES:
            raise ValueError(f"ai_check must be one of {MODES}")
        return v

    @field_validator("shipment_check")
    @classmethod
    def _shipment_check(cls, v):
        from app.core.shipment_check import MODES

        if v is not None and v not in MODES:
            raise ValueError(f"shipment_check must be one of {MODES}")
        return v

    @field_validator("mode")
    @classmethod
    def _mode(cls, v):
        if v is not None and v not in INTAKE_MODES:
            raise ValueError(f"mode must be one of {INTAKE_MODES}")
        return v


class IntakeRuleOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    source_id: str
    destination_mailbox_id: str
    destination_email: str | None = None
    name: str
    must_contain: list[str]
    any_of: list[str]
    never_if: list[str]
    senders_allowed: list[str]
    senders_blocked: list[str]
    to_contains: list[str] | None = None
    body_contains: list[str] | None = None
    has_attachment: bool = False
    attachment_name_contains: list[str] | None = None
    attachment_types: list[str] | None = None
    priority: int
    active: bool
    # "Every mail in this thread is a new pre-alert" - on since this moment (None = off)
    each_mail_new_from: datetime | None = None
    # This rule's own approval: approved / new / changed (edited since - it forwards on approved_version until
    # the edit is approved) / off (app/core/mail_intake.rule_state), with the approved copy to compare
    approval: str = "new"
    approved_version: dict | None = None
    approved_destination_email: str | None = None
    approved_at: datetime | None = None
    approved_by: str = ""
    waiting_mails: int = 0
    origin: str = ""                 # where it came from ("AI suggestion, approved by ... on ..."); "" = by hand
    last_match_at: datetime | None = None   # the last mail it took (any decision); quiet 30 days = clean-up
    quiet: bool = False              # approved, older than 30 days, and no mail for 30 days

    # A word list saved empty (null) must never break the Filters / Approval screens (kamatchi@, 19 Dec 2026)
    _no_null = field_validator("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked",
                               mode="before")(classmethod(lambda cls, v: list(v or [])))


def _clean_types(v):
    from app.models.mail_intake import ATTACHMENT_TYPES

    out = [str(x).strip().lower() for x in (v or []) if str(x).strip()]
    bad = [x for x in out if x not in ATTACHMENT_TYPES]
    if bad:
        raise ValueError(f"attachment type must be one of {list(ATTACHMENT_TYPES)}")
    return list(dict.fromkeys(out))


class IntakeRuleIn(BaseModel):
    source_id: str
    destination_mailbox_id: str
    name: str
    must_contain: list[str] = []
    any_of: list[str] = []
    never_if: list[str] = []
    senders_allowed: list[str] = []
    senders_blocked: list[str] = []
    to_contains: list[str] = []
    body_contains: list[str] = []
    has_attachment: bool = False
    attachment_name_contains: list[str] = []
    attachment_types: list[str] = []
    priority: int = 100
    active: bool = True
    each_mail_new: bool = False      # see MailIntakeRule.each_mail_new_from

    _lists = field_validator("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked", "to_contains",
                             "body_contains", "attachment_name_contains", mode="before")(
        classmethod(lambda cls, v: _clean_list(v)))
    _types = field_validator("attachment_types", mode="before")(classmethod(lambda cls, v: _clean_types(v)))


class IntakeRuleUpdate(BaseModel):
    destination_mailbox_id: str | None = None
    name: str | None = None
    must_contain: list[str] | None = None
    any_of: list[str] | None = None
    never_if: list[str] | None = None
    senders_allowed: list[str] | None = None
    senders_blocked: list[str] | None = None
    to_contains: list[str] | None = None
    body_contains: list[str] | None = None
    has_attachment: bool | None = None
    attachment_name_contains: list[str] | None = None
    attachment_types: list[str] | None = None
    priority: int | None = None
    active: bool | None = None
    each_mail_new: bool | None = None

    _types = field_validator("attachment_types", mode="before")(
        classmethod(lambda cls, v: None if v is None else _clean_types(v)))


class IntakeLogOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    source_id: str
    uid: int | None
    sender: str
    subject: str
    rule_name: str
    decision: str
    reason: str
    flag: str = ""                   # shipment check: same_number / would_hold / new_number
    ai_answer: str = ""              # AI check: yes / no / unsure ("" = not asked)
    ai_note: str = ""
    destination_email: str
    created_at: datetime


class RuleSuggestionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    source_id: str
    name: str
    senders_allowed: list[str]
    must_contain: list[str]
    never_if: list[str]
    destination_mailbox_id: str | None = None
    destination_email: str | None = None
    examples: list[dict]
    test: dict
    status: str
    rule_id: str | None = None
    decided_by: str = ""
    decided_at: datetime | None = None
    created_at: datetime


class RuleSuggestionApprove(BaseModel):
    destination_mailbox_id: str | None = None
    must_contain: list[str] | None = None
    never_if: list[str] | None = None

    _lists = field_validator("must_contain", "never_if", mode="before")(
        classmethod(lambda cls, v: None if v is None else _clean_list(v)))
