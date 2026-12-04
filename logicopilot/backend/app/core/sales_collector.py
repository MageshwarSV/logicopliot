"""Sales portal collecting agent (2026-12-05): finds customs brokers / CHAs in Chennai and puts them in
the sales portal as leads (source "agent"), through the same import as the Import page - so a company
we already have is never added twice, only its blank details are filled.

Legal sources only:
  1. Google Maps business listings - the Google Places API (New), Text Search. Needs
     GOOGLE_PLACES_API_KEY in the server .env; each run stops after `max_searches` Google requests.
  2. The company's own website - home page + its contact page, only where robots.txt allows us:
     email, extra phones, the services it mentions, a CB licence number if printed.
  (The Chennai Customs licensed-broker list is pasted on the Import page: company + cb_license.)
Never JustDial / IndiaMART / LinkedIn - their terms forbid it.

A run is started from the Import page (Super Admin) and runs in the background; its progress and
counts live in SalesCollectRun."""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

log = logging.getLogger(__name__)

# Where customs brokers sit in Chennai: the port / Parrys belt, the airport belt, the industrial west.
CHENNAI_AREAS = [
    "Parrys", "Mannady", "Broadway", "George Town", "Royapuram", "Tondiarpet", "Washermanpet", "Egmore",
    "Nungambakkam", "T. Nagar", "Guindy", "Alandur", "Meenambakkam", "Pallavaram", "Tambaram", "Ambattur",
    "Anna Nagar", "Madhavaram", "Ennore", "Sriperumbudur",
]
SEARCH_TERMS = ["customs broker", "custom house agent", "customs clearing agent"]

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.addressComponents",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.websiteUri", "places.googleMapsUri",
    "places.businessStatus", "nextPageToken",
])
CHENNAI_CENTRE = {"latitude": 13.0827, "longitude": 80.2707}
USER_AGENT = "Mozilla/5.0 (compatible; LeadCollector/1.0)"
MAX_PAGES_PER_QUERY = 3          # 20 results a page
MAX_WEBSITES = 300               # per run
PAGE_BYTES = 800_000             # read no more of a page than this

# A business is kept only when its name or website says it is in this trade.
TRADE_WORDS = re.compile(r"custom|\bcha\b|clearing|forward|shipping|logistic|cargo|freight|impex|export|import|maritime|ocean", re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+91[\s-]?|\b0)?(?:[6-9]\d{4}[\s-]?\d{5}|44[\s-]?\d{4}[\s-]?\d{4})\b")
LICENCE_RE = re.compile(r"(?:CB|CHA|Customs\s+Broker)\s*(?:Licen[cs]e)?\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,29})", re.I)
SERVICE_WORDS = {
    "Air Import": r"air\s*(?:freight\s*)?import", "Air Export": r"air\s*(?:freight\s*)?export",
    "Sea Import": r"(?:sea|ocean)\s*(?:freight\s*)?import", "Sea Export": r"(?:sea|ocean)\s*(?:freight\s*)?export",
}
STALE_AFTER = timedelta(hours=2)


# ------------------------------------------------------------------ Google Places

def search_places(client: httpx.Client, key: str, query: str, page_token: str = "") -> dict:
    body: dict = {"textQuery": query, "pageSize": 20, "regionCode": "IN", "languageCode": "en",
                  "locationBias": {"circle": {"center": CHENNAI_CENTRE, "radius": 40000.0}}}
    if page_token:
        body["pageToken"] = page_token
    r = client.post(PLACES_URL, json=body, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": PLACES_FIELDS}, timeout=20)
    if r.status_code != 200:
        msg = ""
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        raise RuntimeError(f"Google Places {r.status_code}: {msg or r.text[:200]}")
    return r.json()


def _area(place: dict, fallback: str) -> str:
    for want in ("sublocality_level_1", "sublocality", "neighborhood"):
        for c in place.get("addressComponents") or []:
            if want in (c.get("types") or []):
                return c.get("longText") or c.get("shortText") or fallback
    return fallback


def in_chennai(address: str) -> bool:
    return bool(re.search(r"chennai|tamil nadu|\b6\d{5}\b", address or "", re.I))


def place_to_row(place: dict, area: str) -> dict | None:
    """A Google listing -> an import row, or None when it is closed, outside Chennai or not in the trade."""
    name = ((place.get("displayName") or {}).get("text") or "").strip()
    address = place.get("formattedAddress") or ""
    if not name or place.get("businessStatus") == "CLOSED_PERMANENTLY" or not in_chennai(address):
        return None
    website = place.get("websiteUri") or ""
    if not TRADE_WORDS.search(f"{name} {website}"):
        return None
    return {"company": name, "phone": place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber") or "",
            "address": address, "area": _area(place, area), "website": website, "city": "Chennai",
            "source_ref": place.get("googleMapsUri") or f"google:{place.get('id', '')}"}


# ------------------------------------------------------------------ company websites

def _text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", " ", html))).strip()


def _allowed(client: httpx.Client, url: str, cache: dict) -> bool:
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    if base not in cache:
        rp = RobotFileParser()
        try:
            r = client.get(f"{base}/robots.txt", timeout=8)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rp.parse([])
        cache[base] = rp
    return cache[base].can_fetch(USER_AGENT, url)


def _get(client: httpx.Client, url: str) -> str:
    with client.stream("GET", url, timeout=10, follow_redirects=True) as r:
        if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
            return ""
        out = b""
        for chunk in r.iter_bytes():
            out += chunk
            if len(out) > PAGE_BYTES:
                break
        return out.decode(r.encoding or "utf-8", errors="replace")


def read_website(client: httpx.Client, url: str, robots: dict | None = None) -> dict:
    """Home page + contact page -> {emails, phones, services, licence}. Empty when robots.txt says no."""
    robots = {} if robots is None else robots
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    found: dict = {"emails": [], "phones": [], "services": [], "licence": ""}
    try:
        if not _allowed(client, url, robots):
            return found
        home = _get(client, url)
        pages = [home]
        m = re.search(r"""href=["']([^"']*contact[^"']*)["']""", home, re.I)
        if m:
            contact = urljoin(url, m.group(1))
            if urlparse(contact).netloc == urlparse(url).netloc and _allowed(client, contact, robots):
                pages.append(_get(client, contact))
    except (httpx.HTTPError, ValueError) as e:
        log.info("sales collector: %s unreadable (%s)", url, e)
        return found
    raw = " ".join(pages)
    text = _text(raw)
    mails = EMAIL_RE.findall(" ".join(re.findall(r"mailto:([^\"'?]+)", raw)) + " " + text)
    found["emails"] = list(dict.fromkeys(e.lower() for e in mails if not e.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"))))[:3]
    found["phones"] = list(dict.fromkeys(re.sub(r"[^\d+]", "", p) for p in PHONE_RE.findall(text)))[:3]
    found["services"] = [s for s, rx in SERVICE_WORDS.items() if re.search(rx, text, re.I)]
    lic = LICENCE_RE.search(text)
    found["licence"] = lic.group(1) if lic else ""
    return found


def enrich(row: dict, site: dict) -> dict:
    if site["emails"]:
        row["email"] = site["emails"][0]
    own = re.sub(r"\D", "", row.get("phone", ""))[-10:]
    other = [p for p in site["phones"] if re.sub(r"\D", "", p)[-10:] != own]
    if not row.get("phone") and other:
        row["phone"], other = other[0], other[1:]
    if other:
        row["alt_phone"] = other[0]
    if site["licence"]:
        row["cb_license"] = site["licence"]
    if site["services"]:
        row["notes"] = f"Website mentions: {', '.join(site['services'])}"
    return row


# ------------------------------------------------------------------ the run

def new_client() -> httpx.Client:
    """The run's HTTP client (tests swap this for a fake internet)."""
    return httpx.Client(headers={"User-Agent": USER_AGENT})


def queries_for(areas: list[str], terms: list[str]) -> list[tuple[str, str]]:
    return [(f"{t} in {a}, Chennai", a) for a in areas for t in terms]


def mark_stale(db: Session) -> None:
    """A run still 'running' long after it started died with a restart."""
    from app.models.sales import SalesCollectRun

    cutoff = datetime.now(timezone.utc) - STALE_AFTER
    for r in db.query(SalesCollectRun).filter(SalesCollectRun.status == "running").all():
        started = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        if started < cutoff:
            r.status, r.error, r.finished_at = "failed", "Stopped (the server restarted during the run).", datetime.now(timezone.utc)
    db.commit()


def run_collection(run_id: str, session_factory: sessionmaker, client: httpx.Client | None = None) -> None:
    """The background run: Google searches -> keep the trade's Chennai businesses -> read their
    websites -> import (duplicates only fill blanks). Counts are saved as it goes."""
    from app.api.v1.sales import LeadIn, import_rows
    from app.models.sales import SalesCollectRun
    from app.models.user import User

    db = session_factory()
    own_client = client is None
    client = client or new_client()
    run = db.get(SalesCollectRun, run_id)
    if run is None:
        db.close()
        return

    def note(line: str) -> None:
        run.log = (run.log or [])[-40:] + [f"{datetime.now(timezone.utc).strftime('%H:%M')} {line}"]
        db.commit()

    try:
        key = get_settings().google_places_api_key
        rows: dict[str, dict] = {}
        for query, area in queries_for(run.areas, run.terms):
            if run.searches >= run.max_searches:
                note(f"Stopped at the limit of {run.max_searches} Google searches.")
                break
            token = ""
            for _ in range(MAX_PAGES_PER_QUERY):
                if run.searches >= run.max_searches:
                    break
                data = search_places(client, key, query, token)
                run.searches += 1
                for place in data.get("places") or []:
                    row = place_to_row(place, area)
                    if row and place.get("id") not in rows:
                        rows[place["id"]] = row
                token = data.get("nextPageToken") or ""
                if not token:
                    break
            run.found = len(rows)
            db.commit()
        note(f"{run.searches} Google searches, {run.found} customs / logistics businesses in Chennai.")

        with_site = [r for r in rows.values() if r.get("website")][:MAX_WEBSITES]
        robots: dict = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            sites = list(pool.map(lambda r: read_website(client, r["website"], robots), with_site))
        for r, site in zip(with_site, sites):
            enrich(r, site)
        run.websites_checked = len(with_site)
        note(f"Read {len(with_site)} company websites.")

        user = db.get(User, run.started_by_id) if run.started_by_id else None
        if user is None:
            raise RuntimeError("The person who started the run no longer exists.")
        out = import_rows(db, [LeadIn(**r) for r in rows.values()], user, "agent")
        run.added, run.updated, run.skipped = out["added"], out["updated"], out["skipped"]
        run.status, run.finished_at = "done", datetime.now(timezone.utc)
        note(f"Added {out['added']} new leads, filled details on {out['updated']}, {out['skipped']} already known.")
    except Exception as e:  # noqa: BLE001 - the run must end with its reason on screen
        log.exception("sales collector run %s failed", run_id)
        db.rollback()
        run = db.get(SalesCollectRun, run_id)
        run.status, run.error, run.finished_at = "failed", str(e)[:1000], datetime.now(timezone.utc)
        db.commit()
    finally:
        if own_client:
            client.close()
        db.close()
