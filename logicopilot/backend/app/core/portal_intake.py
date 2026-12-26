"""Portal intake: take the pre-alerts a customer puts on its own web portal (Dec 2026, 4S / Foxconn).

Some customers do not mail their pre-alerts: they put each shipment, with its invoice and bill of lading, on their
customs portal, and the operations team logs in and takes it by hand. Here Cargora keeps ONE logged-in browser per
portal (Super Admin > Mail intake > Portals), looks every few minutes for new requests, and turns each into a
pre-alert mail - subject, the request's details, its files - put into the chosen Cargora mailbox. From there the
email puller makes the job exactly as for any other pre-alert.

  * The login is done by a person. Cargora fills the saved user and password; the picture code and the mailed code
    are shown on / asked for on the Portals tab and typed by someone. No code here reads the picture. The mailed code is
    taken from its mailbox when one is saved on the portal (portal_code_mail.py), once per login. After that the
    browser stays logged in; when the portal ends the session the status says "Login needed" and nothing is taken.
    A login is never retried by itself - wrong tries could lock the customer's account.
  * Read only. The portal is asked for lists, details and files (all GET). Nothing is uploaded, saved or confirmed.
  * One login takes several shipment types (PortalRoute): each has its own custom house, mailbox, mode and start time.
  * Nothing older than "Start from" is taken, and a request whose checklist, BE or SB is already on the portal is left
    alone - the team has done it by hand.
  * Each request is one PortalShipment row, so it is sent once. The mail's Message-ID comes from the request number:
    if the server stops between the copy and the save, the next check finds the mail already there.

Runs in the process that owns "mail_intake" (the worker), in one thread - Playwright's browser belongs to its thread.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.mail_crypto import decrypt_secret, encrypt_secret
from app.models.portal_intake import SHIPMENT_TYPES, PortalRoute, PortalShipment, PortalSource

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")       # the browser says this zone to the portal, which answers in it
TICK_S = 3                           # how soon a typed code is used
LOGIN_WAIT_S = 600                   # a code nobody types is given up after this long
PAGE_SIZE = 20
MAX_PAGES = 50                       # 1,000 newest entries: a wrong date never walks the whole portal
MAX_NEW_PER_CHECK = 20               # the rest follow at the next check
MAX_ATTEMPTS = 5
NO_FILES_HOURS = 48                  # a request without files is looked at again for this long
MAX_FILE_MB = 40
EXCEL = (".xls", ".xlsx", ".xlsm")

_started = False


class LoginNeeded(Exception):
    """The portal no longer accepts the session."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def portal_time(text: str | None) -> datetime | None:
    """The portal's "24-12-2026 17:46:17" (or only the day) as a moment."""
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime((text or "").strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------------------- the portal's own answers

class FoxconnPortal:
    """The Foxconn customs platform's lists, details and files. `get(path, params)` returns the answer's JSON and
    `get_file(path, params)` its bytes; both raise LoginNeeded when the session is over."""

    # {doc}: "be" = Bill Of Entry (import), "sb" = Shipping Bill (export); the portal keeps both the same way
    LIST = "/api/india/declaration/{doc}/cb-operation/page"
    DETAIL = "/api/india/declaration/{doc}/req-summary/get"
    INVOICES = "/api/india/declaration/{doc}/req-invoice/page"
    FILES = "/api/india/declaration/apply-attach/page"
    FILE = "/api/india/declaration/apply/attach-download"

    def __init__(self, get, get_file):
        self._get, self._get_file = get, get_file

    def _rows(self, path: str, params: dict) -> list[dict]:
        return list(((self._get(path, params) or {}).get("result") or {}).get("list") or [])

    def requests(self, doc: str, page_no: int, custom_house: str) -> list[dict]:
        """One page of the Bill Of Entry or Shipping Bill list, newest day first."""
        return self._rows(self.LIST.format(doc=doc), {"pageSize": PAGE_SIZE, "pageNo": page_no, "cusHouseCode": custom_house,
                                                      **({"decDoc": "BOE"} if doc == "be" else {})})

    def detail(self, doc: str, request_no: str) -> dict:
        d = (self._get(self.DETAIL.format(doc=doc), {"demandNo": request_no}) or {}).get("result")
        if not d:
            raise RuntimeError("the portal gave no details for this request")
        return d

    def invoices(self, doc: str, request_no: str) -> list[dict]:
        return self._rows(self.INVOICES.format(doc=doc), {"pageNo": 1, "pageSize": 100, "demandNo": request_no})

    def files(self, request_no: str) -> list[dict]:
        return self._rows(self.FILES, {"pageNo": 1, "pageSize": 100, "demandNo": request_no})

    def download(self, file: dict) -> bytes:
        return self._get_file(self.FILE, {"path": file.get("path") or ""})


# ------------------------------------------------------------------------------------- the pre-alert mail

def _clean(v) -> str:
    """One line of plain text: portal text never starts a new mail header."""
    return " ".join(str(v if v is not None else "").split())


def safe_name(name: str) -> str:
    base = PurePosixPath(_clean(name).replace("\\", "/")).name
    return re.sub(r'[<>:"|?*\x00-\x1f]', "_", base).strip(" .")[:180] or "document"


def message_id(src: PortalSource, request_no: str) -> str:
    return f"<portal-{src.kind}-{re.sub(r'[^A-Za-z0-9._-]', '-', request_no)}@portal-intake.invalid>"


def subject_for(src: PortalSource, shipment_type: str, request_no: str, house_bill: str) -> str:
    hbl = f" // HBL NO: {_clean(house_bill)}" if _clean(house_bill) else ""
    return f"PRE ALERT // {_clean(src.name)}{hbl} // {_clean(request_no)} // {shipment_type}"[:480]


def build_mail(src: PortalSource, shipment_type: str, request_no: str, detail: dict, invoices: list[dict],
               files: list[tuple[str, bytes]], *, to: str, excel_as_is: bool) -> bytes:
    """The request as a pre-alert mail. Excel files go inside a zip: the puller reads a directly attached Excel only
    on an "Excel by sheet" template (excel_as_is), but converts one inside a zip on every template."""
    import mimetypes

    m = EmailMessage()
    m["From"] = f'"{_clean(src.name).replace(chr(34), "")}" <portal@portal-intake.invalid>'
    m["To"] = to
    m["Subject"] = subject_for(src, shipment_type, request_no, detail.get("hblNo") or "")
    m["Date"] = format_datetime(_now())
    m["Message-ID"] = message_id(src, request_no)
    m["X-Cargora-Portal-Request"] = _clean(request_no)

    def line(label: str, *values) -> str | None:
        text = " ".join(_clean(v) for v in values if _clean(v))
        return f"{label}: {text}" if text else None

    d = detail
    export = SHIPMENT_TYPES[shipment_type][0] == "sb"
    party = "Exporter" if export else "Importer"
    body = [line("Request number", request_no), line("Applied on", d.get("applyTime")),
            line("Type", d.get("templateName") or d.get("decBizTypeName")), line("Shipment", shipment_type),
            line("Custom house", d.get("cusHouseCode")), line("HBL number", d.get("hblNo")), line("HBL date", d.get("hblDate")),
            line("Buyer" if export else "Supplier", _other_party(d, {}, SHIPMENT_TYPES[shipment_type][0])),
            line("Buyer address", d.get("consigneeAddressDetails")) if export else None, line("Supplier address", d.get("vendorAddress")),
            line(party, d.get("corpName")), line(f"{party} GSTIN", d.get("gstin")), line("AD code", d.get("authorizedDealerCode")),
            line("Gross weight", d.get("grossWeight")), line("Packages", d.get("packageQty"), d.get("packageCode")),
            line("Invoice terms", d.get("invoiceTermsName") or d.get("invoiceTerms"))]
    for inv in invoices:
        body.append(line("Invoice", inv.get("invoiceNo"), "dated", inv.get("invoiceDate"), "value", inv.get("invoiceValue"),
                         inv.get("invoiceCurrency"), inv.get("incoTerms")))
    m.set_content("Pre-alert taken by Cargora from the customer's portal.\n\n" + "\n".join(x for x in body if x) + "\n")

    def is_excel(n: str) -> bool:
        return n.lower().endswith(EXCEL)

    direct = [f for f in files if excel_as_is or not is_excel(f[0])]
    sheets = [f for f in files if f not in direct]
    if sheets:
        buf = io.BytesIO()
        used: set[str] = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i, (name, data) in enumerate(sheets, 1):
                n = name if name.lower() not in used else f"{i}_{name}"
                used.add(n.lower())
                z.writestr(n, data)
        direct.append((f"{safe_name(request_no)}_excel.zip", buf.getvalue()))
    for name, data in direct:
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        main, _, sub = kind.partition("/")
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m.as_bytes()


# ------------------------------------------------------------------------------------------- one check

def _row(db: Session, src: PortalSource, route: PortalRoute, request_no: str) -> PortalShipment:
    row = db.query(PortalShipment).filter(PortalShipment.source_id == src.id, PortalShipment.request_no == request_no).first()
    if row is None:
        row = PortalShipment(tenant_id=src.tenant_id, source_id=src.id, request_no=request_no, decision="error", files=[], attempts=0)
        db.add(row)
    row.shipment_type, row.custom_house = route.shipment_type, route.custom_house
    return row


def _other_party(detail: dict, entry: dict, doc: str) -> str:
    """The supplier; on an export the buyer - the portal's vendor name is only a code there, the address starts with the name."""
    if doc == "sb":
        lines = str(detail.get("consigneeAddressDetails") or "").strip().splitlines()
        return _clean((lines[0] if lines else "") or detail.get("vendorName") or entry.get("receiverName"))
    return _clean(detail.get("vendorName") or entry.get("consignorName"))


def _done_by_hand(entry: dict) -> str | None:
    if _clean(entry.get("beNo")):
        return "The portal already has a BE number for it."
    if _clean(entry.get("sbNo")) or _clean(entry.get("sbPath")):
        return "The portal already has its Shipping Bill."
    if _clean(entry.get("checkListPath")):
        return "Its checklist is already on the portal."
    return None


def take(db: Session, src: PortalSource, route: PortalRoute, portal, entry: dict, *, send, forced: bool = False) -> PortalShipment:
    """One portal request -> its row, and (mode On, or a person pressed Send) its pre-alert mail."""
    no = _clean(entry.get("demandNo"))
    doc = SHIPMENT_TYPES[route.shipment_type][0]
    row = _row(db, src, route, no)
    row.attempts = (row.attempts or 0) + 1
    try:
        detail = portal.detail(doc, no)
        row.applied_at = portal_time(detail.get("applyTime")) or portal_time(entry.get("createdDate"))
        row.house_bill = _clean(detail.get("hblNo") or entry.get("hblNo"))[:100]
        row.supplier = _other_party(detail, entry, doc)[:300]
        row.subject = subject_for(src, route.shipment_type, no, row.house_bill)
        by_hand = _done_by_hand(entry)
        if not forced and (row.applied_at is None or row.applied_at < _aware(route.start_from)):
            row.decision, row.note = "old", ("Applied before the start time." if row.applied_at else "The portal gave no application time.")
        elif not forced and by_hand:
            row.decision, row.note = "by_hand", by_hand
        else:
            listed = portal.files(no)
            row.files = [safe_name(f.get("attachName") or "") for f in listed]
            if not listed:
                row.decision, row.note = "no_files", "No file on the portal yet - looked at again at every check."
            elif not forced and route.mode != "on":
                row.decision, row.note = "watch", "Watch only: it would be sent."
            else:
                files = [(n, portal.download(f)) for n, f in zip(row.files, listed)]
                empty = [n for n, b in files if not b]
                if empty:
                    raise RuntimeError(f"the portal gave an empty file: {', '.join(empty)}")
                send(db, src, route, no, detail, portal.invoices(doc, no), files)
                row.decision, row.note, row.sent_at = "sent", "", _now()
    except LoginNeeded:
        db.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - one bad request never stops the others
        row.decision, row.note = "error", _clean(f"{type(exc).__name__}: {exc}")[:900]
        logger.warning("portal intake %s: %s failed: %s", src.name, no, row.note)
    db.commit()
    return row


def _look_again(row: PortalShipment, now: datetime) -> bool:
    if row.decision == "no_files":
        return (_aware(row.applied_at) or now) > now - timedelta(hours=NO_FILES_HOURS)
    return row.decision == "error" and (row.attempts or 0) < MAX_ATTEMPTS


def check(db: Session, src: PortalSource, route: PortalRoute, portal, *, send=None) -> dict:
    """The new requests of one shipment type at one custom house, oldest first. Queued ones (a person pressed Send) go whatever the mode."""
    send = send or send_mail
    now = _now()
    known = {r.request_no: r for r in db.query(PortalShipment).filter(PortalShipment.source_id == src.id).all()}
    counts: dict[str, int] = {}
    for row in [r for r in known.values() if r.decision == "queued" and (r.shipment_type, r.custom_house) == (route.shipment_type, route.custom_house)]:
        d = take(db, src, route, portal, {"demandNo": row.request_no}, send=send, forced=True).decision
        counts[d] = counts.get(d, 0) + 1
    first_day = _aware(route.start_from).astimezone(IST).date()
    doc, letter = SHIPMENT_TYPES[route.shipment_type]
    new: list[dict] = []
    seen: set[str] = set()
    for page_no in range(1, MAX_PAGES + 1):
        entries = portal.requests(doc, page_no, route.custom_house)
        recent = 0
        for e in entries:
            no, made = _clean(e.get("demandNo")), portal_time(e.get("createdDate"))
            if made is None or made.date() >= first_day:
                recent += 1
            else:
                continue
            if (not no or no in seen or _clean(e.get("transMode")).upper() != letter
                    or _clean(e.get("cusHouseCode")).upper() != route.custom_house.upper()):
                continue
            seen.add(no)
            if no not in known or _look_again(known[no], now):
                new.append(e)
        if not recent or len(entries) < PAGE_SIZE:
            break
    for e in list(reversed(new))[:MAX_NEW_PER_CHECK]:
        d = take(db, src, route, portal, e, send=send).decision
        counts[d] = counts.get(d, 0) + 1
    return counts


def send_mail(db: Session, src: PortalSource, route: PortalRoute, request_no: str, detail: dict, invoices: list[dict],
              files: list[tuple[str, bytes]]) -> None:
    """Into the Cargora mailbox, unread - unless a mail of this request is already there."""
    from app.core.excel_intake import is_sheet_mode
    from app.core.mail_intake import _already_in, _append, _login
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.template_group import TemplateGroup

    box = db.get(ConnectedMailbox, route.destination_mailbox_id)
    if box is None:
        raise RuntimeError("the Cargora mailbox it goes to is gone")
    if box.tenant_id != src.tenant_id:
        raise RuntimeError("the Cargora mailbox it goes to belongs to another customer now")
    group = db.get(TemplateGroup, box.group_id) if box.group_id else None
    raw = build_mail(src, route.shipment_type, request_no, detail, invoices, files, to=box.email, excel_as_is=is_sheet_mode(group))
    conn = _login(box.host, box.email, box.app_password_encrypted)
    try:
        if not _already_in(conn, message_id(src, request_no)):
            _append(conn, raw)
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------------------------------ the browser

class Browser:
    """One Chromium, with one logged-in page per portal. Used only from the keeper's thread."""

    LIST_VIEW = "/#/customs-center/customs-broker-operations/import-operations"

    def __init__(self):
        self._pw = self._browser = None
        self._pages: dict[str, object] = {}

    def _start(self):
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        from playwright.sync_api import sync_playwright

        from app.core.browser import BROWSER_ARGS

        self.close()
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=True, args=list(BROWSER_ARGS))
        except Exception:  # noqa: BLE001 - Playwright's own Chromium not downloaded: use installed Chrome
            self._browser = self._pw.chromium.launch(headless=True, channel="chrome", args=list(BROWSER_ARGS))
        return self._browser

    def close(self) -> None:
        self._pages.clear()
        for x, stop in ((self._browser, "close"), (self._pw, "stop")):
            try:
                if x is not None:
                    getattr(x, stop)()
            except Exception:  # noqa: BLE001
                pass
        self._browser = self._pw = None

    def forget(self, source_id: str) -> None:
        page = self._pages.pop(source_id, None)
        try:
            if page is not None:
                page.context.close()
        except Exception:  # noqa: BLE001
            pass

    def idle(self) -> bool:
        return not self._pages

    def has(self, source_id: str) -> bool:
        return source_id in self._pages

    def open(self, src: PortalSource, *, fresh: bool = False):
        page = self._pages.get(src.id)
        if page is not None and not fresh and not page.is_closed():
            return page
        self.forget(src.id)
        state = json.loads(decrypt_secret(src.session_encrypted)) if src.session_encrypted and not fresh else None
        ctx = self._start().new_context(viewport={"width": 1440, "height": 900}, locale="en-US",
                                        timezone_id="Asia/Kolkata", storage_state=state)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        self._pages[src.id] = page
        return page

    # ---- login: a person types both codes
    @staticmethod
    def _at_login(page) -> bool:
        return "/login" in page.url

    @staticmethod
    def _message(page) -> str:
        try:
            return _clean(" ".join(page.locator(".el-message--error:visible, .el-form-item__error:visible").all_inner_texts()))[:200]
        except Exception:  # noqa: BLE001
            return ""

    def start_login(self, src: PortalSource) -> str:
        """Opens the login page, fills the saved user and password, and returns the picture code (PNG, base64)."""
        page = self.open(src, fresh=True)
        page.goto(src.url, wait_until="domcontentloaded", timeout=60000)
        page.locator("input[type=password]:visible").first.wait_for(timeout=45000)
        return self.fill_login(src)

    def fill_login(self, src: PortalSource) -> str:
        page = self._pages[src.id]
        page.locator("input[tabindex='1']:visible").first.fill(src.username)
        page.locator("input[type=password]:visible").first.fill(decrypt_secret(src.password_encrypted))
        return self.picture(src)

    def picture(self, src: PortalSource) -> str:
        page = self._pages[src.id]
        return base64.b64encode(page.locator("canvas:visible").first.screenshot()).decode()

    def _logged_in(self, page, seconds: int, *, or_drawer: bool) -> tuple[str, str]:
        """"in", "code" (the mailed code is asked for) or "" (still at the login page), and what the portal said.
        The portal shows its reason for only a few seconds, so it is read while waiting, not afterwards."""
        said, left = "", seconds * 2
        while left > 0:
            if not self._at_login(page):
                return "in", ""
            if or_drawer and page.locator(".el-drawer .getPhone-btn:visible").count():
                return "code", ""
            if not said and (said := self._message(page)):
                left = min(left, 6)              # it said no: 3 more seconds in case it goes on anyway
            page.wait_for_timeout(500)
            left -= 1
        return "", said

    def answer_captcha(self, src: PortalSource, text: str) -> tuple[str, str]:
        page = self._pages[src.id]
        page.locator("input[tabindex='3']:visible").first.fill(text)
        page.locator(".login-btn:visible").first.click()
        res, said = self._logged_in(page, 12, or_drawer=True)
        if res == "code":
            page.locator(".el-drawer .getPhone-btn:visible").first.click()       # the portal mails the code
            page.wait_for_timeout(1500)
            said = self._message(page)
        return res, said

    def answer_code(self, src: PortalSource, text: str) -> tuple[str, str]:
        page = self._pages[src.id]
        page.locator(".el-drawer input:not([disabled]):visible").last.fill(text)
        page.locator(".el-drawer .login-btn:visible").first.click()
        return self._logged_in(page, 15, or_drawer=False)

    def session(self, src: PortalSource) -> str:
        return json.dumps(self._pages[src.id].context.storage_state())

    # ---- reading
    def portal(self, src: PortalSource) -> FoxconnPortal:
        """Opens the Bill Of Entry list, as a person would, and reads on with that page's own session."""
        page = self.open(src)
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(src.url))
        try:
            with page.expect_request(lambda r: FoxconnPortal.LIST.format(doc="be") in r.url, timeout=45000) as got:
                page.goto(origin + self.LIST_VIEW, wait_until="domcontentloaded", timeout=60000)
                page.reload(wait_until="domcontentloaded", timeout=60000)
            headers = got.value.headers      # not all_headers(): it has no time limit, and the reload can end the request it waits for
        except Exception:
            if self._at_login(page):
                raise LoginNeeded("The portal asks for the login again.") from None
            raise
        auth = headers.get("authorization") or ""
        if not auth:
            raise LoginNeeded("The portal page has no session.")
        send = {k: v for k, v in headers.items()
                if not k.startswith(":") and k not in ("host", "content-length", "cookie", "connection", "accept-encoding")}
        token = auth.split(" ", 1)[-1]

        def answer(path: str, params: dict):
            res = page.context.request.get(origin + path, params=params, headers=send, timeout=60000)
            if res.status in (401, 402):
                raise LoginNeeded("The portal ended the session.")
            if not res.ok:
                raise RuntimeError(f"the portal answered {res.status}")
            return res

        def checked(data):
            code = str(data.get("code", 200)) if isinstance(data, dict) else "200"
            if code in ("401", "402"):
                raise LoginNeeded("The portal ended the session.")
            if code not in ("0", "200"):
                raise RuntimeError(f"the portal answered {code}: {_clean(data.get('message'))[:200]}")
            return data

        def get(path: str, params: dict) -> dict:
            return checked(answer(path, params).json())

        def get_file(path: str, params: dict) -> bytes:
            # The portal's own "Details" button passes the session in the address; the address is never logged.
            try:
                res = answer(path, {**params, "auth": token})
            except (LoginNeeded, RuntimeError):
                raise
            except Exception as exc:  # noqa: BLE001 - Playwright's own error text carries the address
                raise RuntimeError(f"could not download the file ({type(exc).__name__})") from None
            data = res.body()
            kind = (res.headers.get("content-type") or "").lower()
            if "json" in kind:
                checked(json.loads(data or b"{}"))
                raise RuntimeError("the portal gave no file")
            if "text/html" in kind:
                raise RuntimeError("the portal gave a web page instead of the file")
            if len(data) > MAX_FILE_MB * 1024 * 1024:
                raise RuntimeError(f"the file is bigger than {MAX_FILE_MB} MB")
            return data

        return FoxconnPortal(get, get_file)


# ------------------------------------------------------------------------------------------- the keeper

def _set_login(src: PortalSource, step: str, note: str = "", picture: str | None = None) -> None:
    src.login_step, src.login_step_at, src.captcha_png, src.answer_encrypted = step, _now(), picture, None
    src.status, src.status_note = "logging_in", note[:500]


def end_login(src: PortalSource, note: str) -> None:
    """Not logged in, and nothing under way: a person has to press Log in."""
    src.login_step, src.login_step_at, src.captcha_png, src.answer_encrypted = "", None, None, None
    src.status, src.status_note, src.live_since = "login_needed", note[:500], None


CODE_LOOK_EVERY_S = 6
CODE_LOOK_FOR_S = 180
_looking: dict[str, dict] = {}        # per portal, only while a login waits for its mailed code: {"next": ..., "until": ...}


def _mailed_code(src: PortalSource) -> str | None:
    """The code from the portal's code mailbox, when it has arrived. One found is used once: if the portal refuses it,
    a person takes over - a login is never tried again and again by itself."""
    if not (src.code_email and src.code_password_encrypted):
        return None
    from app.core.portal_code_mail import read_code

    now = _now()
    look = _looking.setdefault(src.id, {"next": now, "until": now + timedelta(seconds=CODE_LOOK_FOR_S), "since": _aware(src.login_step_at) or now})
    if look["until"] is None or now < look["next"]:
        return None
    try:
        code = read_code(src.code_host, src.code_email, decrypt_secret(src.code_password_encrypted), look["since"])
        note = ""
    except Exception as exc:  # noqa: BLE001 - the person can still type it
        code, note = None, f"Could not read {src.code_email} ({type(exc).__name__}). "
        logger.warning("portal login %s: code mailbox not read: %s", src.name, type(exc).__name__)
    look["next"] = _now() + timedelta(seconds=CODE_LOOK_EVERY_S)
    if code or now >= look["until"]:
        look["until"] = None
    if not code:
        src.status_note = (f"{note or f'No code found in {src.code_email}. '}Type it here." if look["until"] is None
                           else f"{note}Waiting for the code in {src.code_email}. You can also type it.")[:500]
    return code


def login_tick(db: Session, src: PortalSource, browser) -> None:
    """One step of a login under way: open the page, or use the code a person typed."""
    step = src.login_step
    try:
        if step != "code" or src.answer_encrypted:
            if step == "code":
                _looking[src.id] = {"next": None, "until": None, "since": None}      # a person typed it: theirs counts
            else:
                _looking.pop(src.id, None)
        elif browser.has(src.id) and (mailed := _mailed_code(src)):
            src.answer_encrypted = encrypt_secret(mailed)
        if step == "start":
            _set_login(src, "captcha", "Type the code from the picture.", browser.start_login(src))
        elif _now() - (_aware(src.login_step_at) or _now()) > timedelta(seconds=LOGIN_WAIT_S):
            browser.forget(src.id)
            end_login(src, "Nobody typed the code within 10 minutes. Press Log in to start again.")
        elif not browser.has(src.id):
            end_login(src, "The server restarted during the login. Press Log in to start again.")
        elif src.answer_encrypted:
            text = decrypt_secret(src.answer_encrypted)
            src.answer_encrypted = None            # used once, whatever comes of it
            db.commit()
            res, said = (browser.answer_captcha if step == "captcha" else browser.answer_code)(src, text)
            if res == "in":
                src.session_encrypted = encrypt_secret(browser.session(src))
                _set_login(src, "")
                src.login_step_at, src.status, src.live_since, src.last_check_at = None, "live", _now(), None
                src.last_error = None
            elif res == "code":
                _set_login(src, "code", f"The portal did not mail a code: {said}. Press Start again." if said
                           else "The portal mailed a code. Type the newest one here.")
            elif step == "captcha":
                _set_login(src, "captcha", f"Not accepted{': ' + said if said else ''}. Type the code from the new picture.",
                           browser.fill_login(src))
            else:
                _set_login(src, "code", f"Not accepted{': ' + said if said else ''}. Type the code from the newest mail, or press Start again for a new one.")
        else:
            return
    except Exception as exc:  # noqa: BLE001 - the login page did not behave: say so, a person starts again
        logger.warning("portal login %s failed at %s: %s", src.name, step, type(exc).__name__)
        browser.forget(src.id)
        end_login(src, f"The login page did not open or answer as expected ({type(exc).__name__}). Press Log in to try again.")
    db.commit()


def active_routes(db: Session, src: PortalSource) -> list[PortalRoute]:
    return (db.query(PortalRoute).filter(PortalRoute.source_id == src.id, PortalRoute.mode != "paused")
            .order_by(PortalRoute.created_at, PortalRoute.id).all())


def due(src: PortalSource, now: datetime) -> bool:
    last = _aware(src.last_check_at)
    return last is None or (now - last).total_seconds() >= src.check_every_minutes * 60 - TICK_S


def check_tick(db: Session, src: PortalSource, browser) -> None:
    source_id, failed = src.id, []
    try:
        logger.info("portal intake %s: opening the list", src.name)
        portal = browser.portal(src)
        logger.info("portal intake %s: list opened", src.name)
        for route in active_routes(db, src):
            what = f"{route.shipment_type} {route.custom_house}"
            try:
                counts = check(db, src, route, portal)
                if counts:
                    logger.info("portal intake %s, %s: %s", src.name, what, counts)
            except LoginNeeded:
                raise
            except Exception as exc:  # noqa: BLE001 - one type that fails never stops the others
                db.rollback()
                src = db.get(PortalSource, source_id)
                failed.append(_clean(f"{what}: {type(exc).__name__}: {exc}")[:300])
                logger.warning("portal intake %s failed: %s", src.name, failed[-1])
        src.last_error = " / ".join(failed)[:900] or None
        logger.info("portal intake %s: read, keeping the session", src.name)
        src.session_encrypted = encrypt_secret(browser.session(src))      # the portal renews it as it goes
        if failed:
            browser.forget(source_id)        # a stuck page is opened again at the next check
    except LoginNeeded as exc:
        db.rollback()
        src = db.get(PortalSource, source_id)
        browser.forget(source_id)
        src.session_encrypted = None
        end_login(src, f"{exc} Press Log in.")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        src = db.get(PortalSource, source_id)
        browser.forget(source_id)            # a stuck page is opened again at the next check
        src.last_error = _clean(f"{type(exc).__name__}: {exc}")[:500]
        logger.warning("portal intake %s failed: %s", src.name, src.last_error)
    src.last_check_at = _now()
    db.commit()


def tick(db: Session, browser) -> None:
    """Every portal: its login step, or its check when one is due and sending is on (Mail intake's main switch)."""
    from app.core.mail_intake import _tenant_filter, is_on

    only = _tenant_filter()
    now = _now()
    sources = db.query(PortalSource).all()
    ids = {s.id for s in sources}
    for gone in [i for i in list(getattr(browser, "_pages", {})) if i not in ids]:
        browser.forget(gone)
    for src in sources:
        if only and src.tenant_id not in only:
            continue
        if src.login_step:
            login_tick(db, src, browser)
        elif src.status != "live" or not active_routes(db, src):
            if browser.has(src.id):           # switched off, or a login that was stopped
                browser.forget(src.id)
        elif due(src, now) and is_on(db):
            check_tick(db, src, browser)
    if browser.idle():
        browser.close()                       # no portal in use: no Chromium


def start_scheduler() -> bool:
    """Started by main.py next to Mail intake (PORTAL_INTAKE=false = off). With no portal added it only looks at the table."""
    global _started
    from app.core.config import get_settings

    if _started or not get_settings().portal_intake:
        return False

    def loop():
        from app.db.session import SessionLocal

        browser = Browser()
        time.sleep(25)
        while True:
            db = SessionLocal()
            try:
                tick(db, browser)
            except Exception:  # noqa: BLE001 - never stop the loop
                logger.exception("portal intake failed")
            finally:
                db.close()
            time.sleep(TICK_S)

    threading.Thread(target=loop, daemon=True, name="portal-intake").start()
    _started = True
    return True
