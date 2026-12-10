"""Super Admin > Mail intake (app/api/v1/mail_intake.py). The app password goes in, never comes out."""
from datetime import datetime

from pydantic import BaseModel, EmailStr, field_validator

from app.models.mail_intake import INTAKE_MODES


def _clean_list(v):
    return [str(x).strip() for x in (v or []) if str(x).strip()]


class IntakeSourceOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    tenant_id: str
    tenant_name: str | None = None
    email: str
    provider: str
    folder: str
    mode: str
    last_check_at: datetime | None
    check_every_minutes: int | None = None
    start_from: datetime | None = None
    last_forward_at: datetime | None
    last_error: str | None
    last_test: dict | None = None
    rules: int = 0
    forwarded_today: int = 0
    watch_today: int = 0


class IntakeSourceIn(BaseModel):
    tenant_id: str
    email: EmailStr
    app_password: str
    provider: str | None = None       # omitted = detect (Zoho every region, Gmail)
    mode: str = "watch"               # watch | on | paused
    check_every_minutes: int | None = None
    start_from: datetime | None = None    # None = from the first check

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
    mode: str | None = None
    app_password: str | None = None   # replace it (re-tested before saving)
    check_every_minutes: int | None = None   # one of CHECK_EVERY_CHOICES; 0 = back to the server's default
    start_from: datetime | None = None       # read from this moment (again); send null-like via clear_start
    clear_start: bool = False                # true = no start time (from the next check on)

    @field_validator("check_every_minutes")
    @classmethod
    def _every(cls, v):
        from app.models.mail_intake import CHECK_EVERY_CHOICES

        if v is not None and v != 0 and v not in CHECK_EVERY_CHOICES:
            raise ValueError(f"check every must be one of {CHECK_EVERY_CHOICES} minutes")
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
    priority: int
    active: bool


class IntakeRuleIn(BaseModel):
    source_id: str
    destination_mailbox_id: str
    name: str
    must_contain: list[str] = []
    any_of: list[str] = []
    never_if: list[str] = []
    senders_allowed: list[str] = []
    senders_blocked: list[str] = []
    priority: int = 100
    active: bool = True

    _lists = field_validator("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked", mode="before")(
        classmethod(lambda cls, v: _clean_list(v)))


class IntakeRuleUpdate(BaseModel):
    destination_mailbox_id: str | None = None
    name: str | None = None
    must_contain: list[str] | None = None
    any_of: list[str] | None = None
    never_if: list[str] | None = None
    senders_allowed: list[str] | None = None
    senders_blocked: list[str] | None = None
    priority: int | None = None
    active: bool | None = None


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
    destination_email: str
    created_at: datetime
