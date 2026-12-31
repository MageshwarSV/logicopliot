from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./logicopilot.db"

    jwt_secret_key: str = "change-me-to-a-long-random-string"
    jwt_algorithm: str = "HS256"
    # The real inactivity timeout: a session stays alive only as long as SOME request lands
    # within this many minutes of the last one. The access token expiring mid-use is invisible
    # to the user (apiClient's response interceptor silently calls /auth/refresh on the first
    # 401 and retries), but /auth/refresh ROTATES the refresh token too (see auth.py), each new
    # one good for another refresh_token_expire_minutes from THAT moment - so the clock only
    # ever resets on real activity, never on a timer. Previously 15 minutes / 7 DAYS: the
    # refresh token's own week-long window (not the access token's) was the real idle cap, so a
    # user who touched the app even once a week never got logged out at all. The figure that
    # answers "what is the session timeout" is the REFRESH one, per request: log out after 60
    # minutes of no activity (raised from 30 by a later request), not a moment sooner while
    # active.
    #
    # These two MUST NOT be equal, and the access token must expire comfortably FIRST. A
    # refresh is only ever ATTEMPTED once the access token has already expired (apiClient only
    # calls /auth/refresh on a 401), so if the refresh token dies at the same instant there is
    # never a live one left to rotate with: the sliding window cannot slide, and "60 minutes
    # idle" silently becomes a hard 60-minute cap from login that no amount of activity
    # extends. Setting both to 30 (529e422, 22 Oct) and then both to 60 (b176da7, 23 Oct) did
    # exactly that - rotations across the whole UAT database fell from ~40/day to ZERO from
    # 23 Oct onward, and 4S Logistics' operators were thrown back to the login screen on the
    # hour, every hour, mid-job, with "Your session has expired".
    access_token_expire_minutes: int = 15
    refresh_token_expire_minutes: int = 60
    # The PHONE apps (Cargora Manager, Cargora Support) are not the website: nobody shares a
    # phone the way they share an office PC, and a manager who opens the app twice a week was
    # being thrown back to the login screen every single time, because 60 idle minutes had
    # always passed. Their refresh token (only ever issued to a caller that asked for
    # token_response, and carrying an "app" claim) lasts this many days instead, and still
    # slides: every renewal starts a fresh window. So in practice an app session ends only when
    # the user taps Log out, an admin disables the account, or the phone sits unused this long.
    # Theft detection (rotation + family revocation) is unchanged.
    app_refresh_token_expire_days: int = 365

    cors_origins: str = "http://localhost:30300"
    cookie_secure: bool = False

    # Document-extraction stack (onboarding wizard: OCR + prompt generation).
    openai_api_key: str = ""
    # Model choice is per server, in .env - the defaults below are what production and SIT run
    # today, so a merge never switches a model by itself. GPT-6 Luna (the 4-server dev setup,
    # cheaper and ~5x faster) is switched on with BOTH lines in that server's .env:
    #   OPENAI_MODEL=gpt-6-luna
    #   VISION_ENGINE_MODEL=gpt-6-luna
    # Any gpt-6* model works: llm.create_chat_completion_with_retry translates the parameters.
    openai_model: str = "gpt-4o-mini"
    # The model production document classification/extraction use when a Super Admin flips
    # the "extraction_engine" Settings toggle to "page_images" (see
    # app/models/system_setting.py) - kept as its own env-overridable setting, not shared
    # with openai_model above, so it can be pointed at a different model without a code
    # change if this one ever needs more plumbing than expected. Never read by the Template
    # Wizard's own training flow, which always uses openai_model.
    vision_engine_model: str = "gpt-5-mini"
    # The costly model that settles a scan's number or date when the usual model's readings keep
    # differing (app/core/scan_second_read.py), and what one such reading costs us (29-30 Dec 2026:
    # Rs 1.12-1.26): pages are added to the job to cover it. 0 = no pages are added.
    second_read_model: str = "gpt-6.1-terra"
    second_read_cost_inr: float = 1.25
    # Minimum confidence (0-1) Smart Upload's per-page vision classifier requires before
    # trusting a page to a slot - see classify_pages_from_images in app/core/classifier.py.
    # Below this, the page is left unclassified (same Unclassified Pages tray as a page
    # nothing matched at all) rather than guessed into a slot it wasn't confident about.
    # Lowered from 0.85 after JOB-901CC7 showed several genuine-looking pages landing just
    # under that bar (0.78-0.83) - still well above a coin flip, so still a real gate.
    vision_classification_confidence_threshold: float = 0.75
    docai_project_id: str = ""
    docai_location: str = "us"
    docai_processor_id: str = ""
    google_application_credentials: str = "google-credentials.json"
    # Page OCR at intake (app/core/docai.py). "docai" = Google Document AI, as everywhere today.
    # "none" = no OCR call at all: every page reads as "no text", the path every caller already
    # handles (classification and extraction from the page images). For testing on dev whether
    # Document AI can be dropped - nothing is written to the OCR caches while it is "none".
    ocr_engine: str = "docai"
    # Option E: AI computed fields that read ONE document (one file on the job) are asked inside
    # that document's extraction call; the rest get page images when there is no OCR text.
    # OFF by default (and everywhere today): computed fields work exactly as before.
    fold_ai_fields: bool = False
    # OpenAI prompt cache (app/core/llm.py, 31 Dec 2026). "explicit" = nothing is written to OpenAI's
    # cache (a write costs 25% extra) except the fixed instruction of a page-picture read, which is
    # read back at a tenth of the price. What the model is sent does not change. "off" = as before.
    openai_prompt_cache: str = "explicit"
    uploads_dir: str = "uploads"
    # Self-learning ERP loop (app/core/erp_learning.py). OFF until switched on per server; while
    # off nothing pulls from an ERP or compares jobs. Wait days: how long after Cargora sent a job
    # its ERP data counts as FINAL, per stream (JSON; a stream not listed is not learned from).
    # Retention: snapshots and corrections older than this are deleted (4S agreement: 6 months).
    erp_learning_enabled: bool = False   # no longer read: the switch is in Skill Studio > Learn & apply (DB)
    erp_learning_wait_days: str = '{"Air Import": 2}'
    erp_learning_retention_days: int = 183
    # Hours (India time) the scheduled shadow run may visit the ERP: "20-8" = 8 pm to 8 am, outside
    # 4S office hours, so a job is never opened while someone works on it. Per run: ERP_LEARNING_BATCH jobs.
    erp_learning_hours: str = "20-8"
    erp_learning_batch: int = 5
    # How often the night schedule starts a run inside ERP_LEARNING_HOURS (app/core/erp_learning_scheduler.py).
    erp_learning_every_minutes: int = 60
    # How learning downloads its jobs (L2, 2026-12-04): "classic" = one process does all its jobs (as
    # before); "queue" = each job is an item on the Redis learning queue (app/core/erp_learning_queue.py),
    # so a restart resumes the run instead of losing it. Classic until the queue is proven.
    erp_learning_engine: str = "classic"
    # L5: extra ERP logins the learning run may BORROW at night (JSON list, logins stay in .env):
    # [{"id": "maa-night", "label": "...", "branch": "MAA", "user": "...", "password": "...",
    #   "url": "" (= the explorer URL), "hours": "21-7", "weekdays": [6] (empty = every night)}]
    erp_learning_lanes: str = ""
    # Phase 6 (app/core/erp_learning_suggest.py): a correction becomes a suggested skill when at least
    # MIN_JOBS corrected jobs ended with the same value and MIN_SHARE of the jobs in scope did.
    erp_learning_min_jobs: int = 3
    erp_learning_min_share: float = 0.8
    # ERP Screen Map explorer (app/core/erp_explorer.py): its OWN read-only ERP login, separate
    # from the robot's. Set only in the server's .env, never in code. Empty = the explorer won't run.
    liveimpex_explorer_url: str = ""
    liveimpex_explorer_user: str = ""
    liveimpex_explorer_password: str = ""
    # The branch to log in to when the ERP asks (Live IMPEX Pro's second login step). Empty = the
    # branch the ERP shows first. The CLI's --branch overrides it.
    liveimpex_explorer_branch: str = ""
    # The explorer may ask the AI what is stopping a login (a pop-up the rules do not know). Advice
    # only: hard rules decide what may be pressed. False = rules only.
    erp_explorer_ai: bool = True
    # Logged-in ERP browser state and the ERP login/tab lock files (see erp_sessions_dir()).
    # Empty = uploads_dir/erp_sessions, as before. On a split setup the ERP server sets a LOCAL
    # path: uploads_dir is then a shared NFS folder, and these are cookies + flock files that only
    # the ERP server uses - kept off the share (no stale NFS locks, no cookies on other servers).
    erp_sessions_dir: str = ""
    # Verified live against real jobs (Cisco commercial invoice Seller/Ship-From splice, and
    # JOB-92F564's Bill of Lading Shipper-vs-carrier-letterhead splice) before enabling: 22/22
    # fields correct afterward vs 19/22 before, zero regressions found. On: run_extraction and
    # the mark/custom-field recompute paths (app/api/v1/jobs.py) prefer docai.py's
    # structured_text over layout_text for a page where the structure engine
    # (app/core/structure_engine.py) found a genuine multi-column region to fix - falling back
    # to layout_text untouched for every other page. See structure_engine.py's own docstring
    # for what this does and why.
    structure_engine_enabled: bool = True

    # Email auto-pull (IMAP). Documents arrive as attachments; matched to a customer
    # by the sender/recipient address configured per template as `pull_email`.
    gmail_user: str = ""
    gmail_app_password: str = ""
    imap_host: str = "imap.gmail.com"
    # Minutes between automatic inbox polls. 0 disables the background poller
    # (documents are then only pulled when someone clicks "Pull email now").
    email_poll_minutes: int = 0
    # Mail intake / auto-forward (app/core/mail_intake.py): minutes between checks of the customers'
    # own source mailboxes (e.g. airimport@4slogistics.com). 0 = off (tests, local dev). The rules and
    # mailboxes are set in Super Admin > Mail intake; this only says how often, and on which server.
    mail_intake_minutes: int = 0
    # Optional: only these tenants' source mailboxes on THIS server (comma-separated tenant ids) - for a
    # customer's own dedicated server. Empty = every tenant.
    mail_intake_tenants: str = ""
    # Portal intake (app/core/portal_intake.py): checks the customer portals added on Mail intake > Portals. With no
    # portal added it does nothing. Its own setting, so a server that must not read customer mailboxes can still do it.
    portal_intake: bool = True
    # Practice AI (app/core/ai_practice.py) - free testing. Only a server whose .env sets
    # PRACTICE_AI_ALLOWED=1 (SIT) can switch it on; production never sets it.
    practice_ai_allowed: bool = False
    practice_ai_miss_seconds: float = 30.0
    # How many mailboxes are read AT ONCE is a live, database-backed Super Admin setting now
    # (see app.core.system_settings.get_email_poll_workers / SettingsPage), not an env value -
    # changing it should not need a restart. See that module for why: reading a message is
    # genuinely slow (OCR every page, then AI calls per document), so one mailbox with a busy
    # morning used to make every OTHER connected mailbox wait behind it in a sequential loop.

    # How much of the application's own logging reaches the process output. INFO is the useful
    # default: it is what carries "the analyser chose this slot for that file" and the rest of
    # the per-step detail that makes a bad outcome diagnosable. Set WARNING for a quiet log.
    log_level: str = "INFO"

    # Show a real Chrome window for the ERP recorder + entry playback (headed).
    # Requires a desktop session on the machine running the backend. Set false for
    # servers/headless environments.
    browser_headless: bool = True
    # Hard cap on browsers held open at a script's checkpoint ("stay open"). Each one holds
    # roughly 300 MB for as long as it is parked, so this must never be raised blindly:
    # check free memory on the host first. 0 disables parking altogether.
    max_parked_sessions: int = 1
    # Where the durable ERP submission queue lives (app/core/erp_redis_queue.py). EMPTY by
    # default and on any box that has not been set up for it, which keeps the old in-process
    # behaviour exactly: queue in memory, lose the backlog on a restart. Point it at a
    # logical DB of its OWN - .28 already runs another app on db0 - e.g.
    #   REDIS_URL=redis://127.0.0.1:6379/3
    redis_url: str = ""
    # WhatsApp BI Snapshots (app/core/bi_queue.py, logicopilot/whatsapp-worker/). The worker
    # authenticates to /internal/wa with this secret (empty = the feature cannot connect).
    whatsapp_worker_secret: str = ""
    # Support WhatsApp inbox (app/core/support_inbox.py): the one login (email) whose own WhatsApp is
    # linked and who alone sees the page. Empty = the feature is off for everybody.
    support_whatsapp_owner: str = ""
    # The support manager (login email): every new ticket nobody was chosen for goes to this person, who
    # passes it on. Empty = such a ticket stays with nobody, as before.
    support_default_owner: str = ""
    # Sales > Onboarding (app/api/v1/sales_onboarding.py): the one login (email) that sees it. Empty = off for everybody.
    sales_onboarding_owner: str = ""
    # Container Tracking module (logicopilot/tracking): its OWN database - the `tracking` database on the
    # same server (never Cargora's). Empty = the module reports "not set up" and does nothing.
    tracking_database_url: str = ""
    # Container Tracking T12: this server reads BE status from the ERP (spare read-only login, list screens only).
    # ONE server only - the spare user has one session. Off by default.
    tracking_be_reader: bool = False
    # Test mode: comma-separated WhatsApp group ids (…@g.us). When set, nothing is ever sent to any
    # other group - set on SIT; empty on production (ticked groups only).
    whatsapp_test_groups: str = ""

    # WhatsApp Cloud API - Meta's official WhatsApp Business Platform (app/core/wa_cloud.py):
    # messages to individual people from Cargora's own number, via approved templates. Separate
    # from the linked-device group sending above. Values live ONLY in the server's .env - never
    # in code, logs or chat. Empty access token / phone number id = the channel is "not set up".
    # Graph API version: the newest one in Meta's changelog when this was written
    # (v27.0, introduced 4 Nov 2026); the .env may override it.
    whatsapp_graph_api_version: str = "v27.0"
    whatsapp_waba_id: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_id: str = ""
    whatsapp_app_secret: str = ""        # signs every webhook (X-Hub-Signature-256)
    whatsapp_access_token: str = ""      # system-user token
    whatsapp_webhook_verify_token: str = ""
    # Safety: while this is false, template messages go ONLY to the numbers listed in
    # WHATSAPP_TEST_RECIPIENTS (comma-separated, digits with country code) - nobody else can
    # receive anything. Set true only when sending to customers has been agreed.
    whatsapp_cloud_live: bool = False
    whatsapp_test_recipients: str = ""
    # The Meta template BI Snapshots go out with. "cargora_bi_snapshot" carries a line of text under the
    # picture (report, company, period, summary); "cargora_bi_snapshot_image" only a fixed short line.
    # Switch to the second only once Meta has approved it on this WhatsApp account.
    whatsapp_bi_template: str = "cargora_bi_snapshot"
    whatsapp_graph_base: str = "https://graph.facebook.com"

    # Sales portal collecting agent (app/core/sales_collector.py): Google Places API (New) key -
    # empty = the Google part is off. Each run stops after this many Google searches (cost cap).
    google_places_api_key: str = ""
    sales_collect_max_searches: int = 80
    # ... and all runs together stop at this many Google searches a calendar month (IST), under the
    # 1,000 free Text Search requests Google gives each month - so the agent never costs money.
    sales_collect_monthly_searches: int = 900
    # Sales portal phone app (PWA) push notifications - Web Push VAPID keys (app/core/web_push.py).
    # Make them once with `venv/bin/python -m app.core.web_push`; empty = notifications off.
    sales_push_vapid_public: str = ""
    sales_push_vapid_private: str = ""
    sales_push_subject: str = "https://axioralabs.ai"

    # Outbound email for Production Support alerts (app/core/support_alerts.py). Empty host =
    # alerts are still raised and shown on the support screen, just not emailed. Port 465 =
    # SSL, 587 = STARTTLS. A Gmail / Zoho app password works here. Never commit these.
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    # Invoice email (app/core/invoice_email.py) - the billing mailbox (e.g. sales@axioralabs.ai)
    # that SaaS Finance sends invoices from. Empty = the SMTP_* settings above are used. The
    # sender shown on the email is set on SaaS Finance -> Invoice Settings. Never commit these.
    billing_smtp_host: str = ""
    billing_smtp_port: int = 0
    billing_smtp_user: str = ""
    billing_smtp_password: str = ""

    # Automatic printing (app/core/auto_print.py) draws the E-Docket by opening the website's own
    # E-Docket page in a headless browser. Empty = the first CORS origin (the website address).
    print_render_base_url: str = ""

    # Which background work THIS process starts (app/core/process_role.py) - for running the app
    # split over several servers. "all" (the default, and every box today) = one process does
    # everything, exactly as before. "web" = website/API only; "worker" = mail, extraction
    # resume, pipeline, large-job lane; "erp" = ERP queue, branch logins, parked browsers.
    # A split (anything but "all") needs REDIS_URL, so ERP work queued by one process reaches another.
    process_role: str = "all"

    # Mail queue (app/core/mail_queue.py): the background poller only FINDS mail and queues it
    # in Redis; mail workers read it. OFF by default (and everywhere today): the poller reads
    # every mail inside its own cycle, exactly as before. Needs REDIS_URL.
    mail_queue: bool = False
    # Extraction queue (app/core/extract_queue.py): every extraction (auto after a mail, Extract,
    # Re-run, one-document re-read, restart resume) is a Redis queue item, run by the extracting
    # process through the same shared pool. OFF by default (and everywhere today). Needs REDIS_URL.
    extract_queue: bool = False

    # How long the ERP robot waits for an ERP page to load (app/core/browser.py, every
    # page.goto). Was 45000 in seven hard-coded places. Two production runs died on 11 Dec
    # 2026 inside twenty minutes of each other - "Page.goto: Timeout 45000ms exceeded"
    # navigating to NewHomePage.aspx - while the same ERP was answering single clicks in 61.7s
    # and 37.8s on another job, so the site itself was crawling rather than down. A longer
    # wait rides that out; it cannot help an ERP that is actually unreachable, where it only
    # delays the same failure. Raise it per server rather than editing browser.py again.
    erp_page_load_timeout_ms: int = 90000

    # Customers whose invoices print LINES THAT ARE NOT GOODS - a line with no unit price and
    # no amount at all. Comma separated; matched against the names the document itself carries
    # with returnable_defaults.names_the_same_company, so a spelling the paper uses ("Nokia
    # Solutions and Networks Oy") still finds a customer written here as "NOKIA SOLUTIONS AND
    # NETWORKS". A customer whose Tenant Admin rules say they ship returnable crates is already
    # covered without being listed - crate tables are the other reason an invoice prints such
    # lines.
    #
    # Scoped, and measured, because the same rule applied to everyone is WRONG. Across
    # production (11 Dec 2026) it would drop 57 rows, and the big ones are real goods that
    # merely lost their price in the read: 20 on FOXCONN ("DIODE TVS 26V 600W"), 9 on AUTO
    # CNC, 3 on Juniper ("550W COMPACT AC AFO POWER SUPPLY"). Nothing about a row says whether
    # a missing price is a header line or a product the reader fumbled - only the customer
    # does. Nokia's own share of that 57 is ONE row, "PRODUCT CONFIGURATION ITEM", across 445
    # jobs and 4,981 lines.
    unpriced_lines_not_products: str = "NOKIA SOLUTIONS AND NETWORKS"

    # Phase 2 pipeline (app/pipeline/): Redis stage queues, JSON work files, finalizer. OFF by
    # default and on every box that does not say otherwise - with it off nothing is queued and no
    # worker starts, so the app runs exactly as before. Needs REDIS_URL as well.
    pipeline_v2: bool = False
    # Worker threads per stage when the pipeline runs inside the backend process (until it moves
    # to its own logicopilot-worker process).
    pipeline_threads_per_stage: int = 2

    # Parallel OCR (app/core/parallel_ocr.py): how many pages of ONE file are OCR'd at once.
    # 1 = one page at a time, exactly as before (the default everywhere until switched on).
    # A large-job-lane mail uses Platform Settings' "parallel calls" instead, when this is > 1.
    parallel_ocr_workers: int = 1
    # Ceiling on Document AI calls running at once across the WHOLE process - several mails read
    # side by side must not multiply into a burst Document AI throttles.
    parallel_ocr_max_total: int = 12

    # A read interrupted by a restart goes on from the AI answers it already had (app/core/kept_answers.py).
    # Needs Redis. False = it starts again from the first document, as before 31 Dec 2026.
    extract_keep_answers: bool = True
    # Parallel extraction (app/core/parallel_extract.py): how many of ONE job's AI extraction
    # calls run at once (prefetched before the per-document loop). 1 = one at a time, exactly as
    # before. A large-job-lane job uses Platform Settings' "parallel calls" when this is > 1.
    parallel_extract_workers: int = 1
    # Ceiling on prefetched AI calls in flight across the whole process.
    parallel_extract_max_total: int = 12
    # Parallel computed fields (jobs.run_extraction's finishing step): how many of ONE job's AI
    # computed-field calls run at once - same prompts, same answers, made side by side instead
    # of one after another. 1 = one at a time, exactly as before (the default everywhere).
    parallel_computed_workers: int = 1
    # Money checks (app/core/money_checks.py): the invoice's own numbers must add up (line qty x
    # price = amount, sum of lines = Product Value, sum of quantities = total). A failed check is
    # a finding to accept on the verification screen; no value is ever changed. OFF by default.
    money_checks: bool = False
    # Super Admin -> API Cost & Usage: collect OpenAI's real daily cost at 11:55 PM IST and
    # reconcile it the next morning (app/core/api_cost.py). On only where the worker runs on
    # the production OpenAI account (cargora-ai); off everywhere else, so SIT / dev / tests never
    # call the Admin API on a schedule.
    api_cost_recording: bool = False

    # Razorpay (IDFC FIRST Bank's gateway) - a Tenant Admin pays an invoice with "Pay now"
    # (app/core/razorpay_gateway.py). Empty key id/secret = the button is not offered at all.
    # Test keys (rzp_test_...) on SIT, live keys on production - never the same keys on both.
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    # The secret typed into the dashboard's webhook form; Razorpay signs every webhook with it.
    razorpay_webhook_secret: str = ""
    # Gateway charge passed on to the tenant, as a % of the invoice total, plus GST on that
    # charge. 0 = the tenant pays exactly the invoice amount. Set it to the rate agreed with
    # IDFC/Razorpay (a convenience fee must be approved by them first).
    razorpay_fee_percent: float = 0.0
    razorpay_fee_gst_percent: float = 18.0
    razorpay_api_base: str = "https://api.razorpay.com/v1"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def erp_sessions_dir():
    """Where ERP session files and their lock files live (created if missing)."""
    from pathlib import Path

    st = get_settings()
    d = Path(st.erp_sessions_dir) if (st.erp_sessions_dir or "").strip() else Path(st.uploads_dir) / "erp_sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d
