from pydantic import BaseModel, EmailStr, field_validator

MAIL_PROVIDERS = ("gmail", "zoho")


class ConnectedMailboxOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    provider: str
    email: str
    tenant_id: str | None
    tenant_name: str | None = None
    group_id: str | None
    group_name: str | None = None
    paused: bool
    # Ex-Bond subjects - mails matching one never become jobs (app/core/exbond.py).
    exbond_subjects: list[str] = []
    # Attachment-name words that make a mail Ex-Bond when its subject decided nothing (FATP, MLB).
    exbond_attachment_words: list[str] = []
    # Subjects that make a mail a pre-alert whatever is attached; never saved = the defaults.
    prealert_subjects: list[str] = []
    # Exception mails - senders whose mails never become jobs (app/core/exception_senders.py).
    exception_senders: list[str] = []
    # Mail table → ERP setup for those mails (app/core/mail_table_runs.py); None = set aside only.
    table_run_config: dict | None = None

    @field_validator("exbond_subjects", "exbond_attachment_words", "exception_senders", mode="before")
    @classmethod
    def _none_is_empty(cls, v):
        return v or []

    @field_validator("prealert_subjects", mode="before")
    @classmethod
    def _none_is_default(cls, v):
        from app.core.exbond import DEFAULT_PREALERT_SUBJECTS

        return list(DEFAULT_PREALERT_SUBJECTS) if v is None else v


class ConnectMailboxIn(BaseModel):
    email: EmailStr
    app_password: str
    # Omitted = auto-detect (tries every known host for both providers - see
    # _detect_and_verify_mailbox in users.py, reused as-is here).
    provider: str | None = None

    @field_validator("provider")
    @classmethod
    def _provider_must_be_valid(cls, v: str | None) -> str | None:
        if v is not None and v not in MAIL_PROVIDERS:
            raise ValueError(f"provider must be one of {MAIL_PROVIDERS}")
        return v


class UpdateMailboxIn(BaseModel):
    """Every field optional: only what is sent is changed. Sending tenant_id (even to the
    SAME value) when a group_id is already set is the caller's own responsibility to pair
    correctly - the endpoint clears group_id for you only when tenant_id actually changes."""

    tenant_id: str | None = None
    group_id: str | None = None
    paused: bool | None = None
    # The whole list, replacing the saved one (app/core/exbond.clean_phrases tidies it).
    exbond_subjects: list[str] | None = None
    # The whole lists, replacing the saved ones (app/core/exbond.clean_words / clean_phrases).
    exbond_attachment_words: list[str] | None = None
    prealert_subjects: list[str] | None = None
    # The whole list, replacing the saved one (app/core/exception_senders.clean_senders).
    exception_senders: list[str] | None = None
    # The whole Mail table → ERP setup, replacing the saved one (cleaned by clean_config).
    table_run_config: dict | None = None
