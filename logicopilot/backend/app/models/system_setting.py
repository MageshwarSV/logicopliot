from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.extraction_engines import PAGE_IMAGES
from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class SystemSetting(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One global row - not per-tenant, this is a whole-system operator switch.

    Read fresh from the database on every check (see app/core/system_settings.py),
    unlike app.core.config.Settings which is cached for the process lifetime - the whole
    point is a Super Admin can flip these from a button and have it take effect on the
    very next email pull or extraction, with no restart.
    """

    __tablename__ = "system_settings"

    # Stops the email poller (scheduled AND manual "Check mail") before it ever connects to
    # a mailbox - no IMAP connection, no OCR, no AI call wasted while this is on.
    email_pull_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Stops document field extraction (the Extract button, auto-extract after upload, and
    # the email puller's own post-classification extraction step) before any OCR/AI call.
    extraction_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # A Super Admin's own OpenAI API key, set from Settings instead of editing .env and
    # restarting - encrypted at rest (app/core/mail_crypto.py's Fernet helper, despite the
    # module name it is not mail-specific) and never returned by any endpoint once saved,
    # not even masked - a partial value is still something "anyone can take", per the
    # Super Admin who asked for this. NULL means "use the .env default".
    openai_api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    # A SEPARATE key from the one above: OpenAI's own "Admin API key" (Organization > Admin
    # keys on platform.openai.com), the only key type permitted to read organization-level
    # cost/usage data. The regular API key above is used to MAKE calls and has no permission
    # to read what those calls cost — a different credential for a different purpose. Same
    # encryption/write-only handling as the key above. NULL means Spend Analytics shows only
    # this app's own local counts, with no real dollar figure.
    openai_admin_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The Admin key of our TEST server's own OpenAI account: only reads what SIT spent, for Finance > Expenses.
    openai_sit_admin_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    # How many mailboxes the email poller reads at once (see email_puller._pull_inbox).
    # Defaults to 1 deliberately - safe on any server size - rather than guessing a number
    # that might overload a small one. Capped at the server's own CPU count (see
    # app/core/system_settings.max_email_poll_workers) so a Super Admin cannot set a number
    # this machine cannot actually sustain.
    email_poll_workers: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # How many real ERP submissions (browser automation) run at once across the whole app -
    # see app/core/erp_queue.py. Defaults to 1: each worker holds a full Chromium instance
    # open for the length of a real ERP run (well over a minute), and two of the same
    # tenant's script logging into the same ERP account at once is exactly the kind of
    # collision nobody wants discovered live. Capped the same way email_poll_workers is (see
    # app/core/system_settings.max_erp_script_workers) - a number this machine cannot
    # actually sustain is refused, never silently clamped.
    erp_script_workers: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Auto: ignore the number above and size the pool from this server's free memory, CPU
    # cores and load each time an ERP run is queued (system_settings.auto_erp_script_workers).
    erp_script_workers_auto: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Parallel AI/OCR calls inside ONE large job on the large-job lane (app/core/large_job_lane.py).
    large_job_parallel_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=6, server_default="6")

    # off | record | replay - free testing of AI-heavy flows (app/core/ai_practice.py). Only
    # honoured where the server's .env has PRACTICE_AI_ALLOWED=1 (SIT); ignored everywhere else.
    practice_ai_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")

    # A JSON snapshot of the poller's own last cycle (see email_puller._record_cycle_status),
    # read by GET /email/poll-status. Persisted here rather than kept in a plain module-level
    # dict because the backend now runs as several uvicorn --workers processes: only the one
    # holding the singleton lock (app/core/worker_lock.py) ever polls, so any OTHER worker's
    # in-memory copy would sit empty forever even while polling genuinely is happening.
    last_email_cycle_status: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Manually entered by a Super Admin (Spend Analytics > OpenAI Account Balance) - OpenAI
    # has no API, not even via the Admin key, that returns account credit balance or its
    # expiry (confirmed: their own developer community has open feature requests asking for
    # exactly this, unresolved). The only place this figure exists is the platform.openai.com
    # billing dashboard, so it is typed in here rather than built on an unofficial, session-
    # cookie-based endpoint that could break at any time.
    openai_balance_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    openai_balance_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Which engine production document classification and field extraction use:
    # "document_text" (the document's own text, read by OPENAI_MODEL) or
    # "page_images" (the page image, read by VISION_ENGINE_MODEL, skipping the text for
    # the classification/extraction DECISION itself - Document AI still runs underneath for
    # page rendering and table-row-count hints). Never affects the Template Wizard's own
    # demo-extract/prompt-generation flow, which always uses OCR text + gpt-4o-mini - those
    # call sites never read this setting at all, by construction (see app/core/llm.py's
    # build_field_profile and app/api/v1/field_marks.py's demo_extract/test-extract).
    # These two were called "ocr_gpt4o_mini" and "gpt5_mini_vision" until 7 Dec 2026, after
    # the models they were named for had long since been replaced (VISION_ENGINE_MODEL is a
    # setting of its own, on gpt-6-luna). Either name is still accepted wherever this column
    # is read - see app/core/extraction_engines.py.
    # Default changed from the text engine to the page-image one once real-traffic testing
    # (this session) showed the vision engine both cheaper and more accurate per page, AND a
    # real classification bug was found in the OCR-text path's keyword-signature backstop
    # (see classifier.py's _keyword_signature_match) that the vision path doesn't share. Only
    # affects a FRESH install's first-ever row - an already-running server's existing row
    # keeps whatever a Super Admin has it set to; flip it from Settings if you want the new
    # default applied there too.
    extraction_engine: Mapped[str] = mapped_column(Text, nullable=False, default=PAGE_IMAGES)
    # Production Support settings: {"sla": {...minutes}, "alert_emails": [...]}. NULL = the
    # agreed defaults (app/api/v1/support.py DEFAULT_SLA) and no alert emails.
    support_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Self-learning ERP (Skill Studio > Learn & apply): the nightly learning run - pull the ERP's
    # final data with the spare read-only login, compare, suggest skills. Off = it does nothing.
    # Who flipped it last, and when, is shown next to the switch.
    erp_learning_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    erp_learning_changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    erp_learning_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The learning run's schedule, set in Skill Studio > Switches: {"from_hour": 20, "to_hour": 8,
    # "every_minutes": 60, "batch": 5, "streams": {"Air Import": 2}} (stream -> days after sending;
    # a stream left out is not learned). NULL = the .env defaults (app/core/erp_learning.schedule).
    erp_learning_schedule: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The mailbox Skills notices are sent from (Skill Studio > Switches > Mail; app/core/skill_notify.py):
    # {"host", "port", "user", "from", "on"}. The password is kept encrypted (mail_crypto) on its own
    # column. NULL = the server's SMTP_* settings.
    notify_smtp: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Plain wording of the built-in skills (app/core/skill_text.py) - they are built on the fly, so
    # their wording is kept here: {"builtin:<id>": {"title", "what", "why", "by", "src", "at"}}.
    builtin_skill_text: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notify_smtp_password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Sidebar colour of each portal (design system, SaaS Admin > Platform Settings > Design System):
    # {"saas": "#0a4fd6", "tenant": "#0f1b3d", ...} - only colours from app/core/portal_themes.PALETTE.
    # NULL or a missing portal = its default.
    portal_themes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Sales portal (Sales > Team): {"meet_link": the team's one meeting link, put into every online demo;
    # "contact_name" / "contact_phone": who a customer calls to change a demo; "join_name" / "join_phone": the
    # teammate who joins every demo}
    sales_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Mail intake master switch (Super Admin > Mail intake; app/core/mail_intake.py): off = no customer
    # mailbox is read at all, whatever each one's own mode. On by default. Who flipped it last, and when.
    mail_intake_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    mail_intake_changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    mail_intake_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The spare read-only ERP login (SaaS Admin > ERP Script Management > Spare login; app/core/spare_login.py):
    # {"url", "user", "branch", "by", "at"}; NULL = the server's LIVEIMPEX_EXPLORER_* settings. The check is the
    # last "does it log in" answer: {"status": requested | running | ok | failed, "at", "note"}.
    erp_spare_login: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    erp_spare_login_password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    erp_spare_login_check: Mapped[dict | None] = mapped_column(JSON, nullable=True)
