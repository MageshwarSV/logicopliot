"""Sales portal collecting agent (2026-12-05): finds customs brokers / CHAs in Chennai and puts them in
the sales portal as leads (source "agent"), through the same import as the Import page - so a company
we already have is never added twice, only its blank details are filled.

Legal, free sources only:
  1. Google Maps business listings - the Google Places API (New), Text Search. Needs
     GOOGLE_PLACES_API_KEY in the server .env. Kept inside Google's free 1,000 requests a month:
     each run stops after `max_searches`, all runs of a month after SALES_COLLECT_MONTHLY_SEARCHES.
  2. OpenStreetMap - one Overpass API query over Chennai (open data, ODbL; free, fair use).
  3. The company's own website - home page + its contact page, only where robots.txt allows us:
     email, extra phones, the services it mentions, a CB licence number if printed.
  (The Chennai Customs licensed-broker list is read from its PDF on the Import page: parse_licence_pdf.)
Never scraped: Google Maps pages, JustDial, IndiaMART, LinkedIn - their terms forbid it.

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


# ------------------------------------------------------------------ OpenStreetMap

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Greater Chennai incl. the airport belt, Ennore and Sriperumbudur: south, west, north, east.
CHENNAI_BBOX = (12.80, 79.90, 13.35, 80.35)
OSM_NAME_RX = "custom|clearing|freight|forward|shipping|logistic|cargo|impex"


def osm_query() -> str:
    b = ",".join(str(x) for x in CHENNAI_BBOX)
    return (f'[out:json][timeout:90];(nwr["name"~"{OSM_NAME_RX}",i]({b});nwr["office"="logistics"]({b}););'
            "out center tags;")


def fetch_osm(client: httpx.Client) -> list[dict]:
    r = client.post(OVERPASS_URL, data={"data": osm_query()}, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"OpenStreetMap (Overpass) {r.status_code}: {r.text[:200]}")
    return r.json().get("elements") or []


def osm_to_row(el: dict) -> dict | None:
    """An OpenStreetMap shop / office -> an import row, or None when it is not in the trade."""
    t = el.get("tags") or {}
    name = (t.get("name:en") or t.get("name") or "").strip()
    if not name or not (TRADE_WORDS.search(name) or t.get("office") == "logistics"):
        return None
    parts = [t.get(k, "") for k in ("addr:housenumber", "addr:street", "addr:suburb", "addr:city", "addr:postcode")]
    return {"company": name, "phone": t.get("phone") or t.get("contact:phone") or "",
            "email": t.get("email") or t.get("contact:email") or "", "website": t.get("website") or t.get("contact:website") or "",
            "address": ", ".join(x for x in parts if x), "area": t.get("addr:suburb") or t.get("addr:district") or "",
            "city": "Chennai", "source_ref": f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id', '')}"}


# ------------------------------------------------------------------ Chennai Customs licence list (PDF)

_COLS = {"company": r"name", "cb_license": r"licen|cb\s*no|registration", "address": r"address",
         "phone": r"phone|mobile|tel|contact\s*no", "email": r"e-?mail"}


def parse_licence_pdf(data: bytes) -> list[dict]:
    """The Customs licensed-broker list (a PDF of tables) -> rows {company, cb_license, address, phone,
    email}. Finds each table's header by its words (Name / Licence No / Address ...)."""
    import pymupdf

    rows: list[dict] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        cols: dict[str, int] | None = None
        for page in doc:
            for table in page.find_tables().tables:
                for trow in table.rows:
                    # Each cell's own text box keeps the spaces between words (table.extract() can drop them).
                    cells = [re.sub(r"\s+", " ", page.get_textbox(c) if c else "").strip() for c in trow.cells]
                    head = {k: i for k, rx in _COLS.items() for i, c in enumerate(cells) if re.search(rx, c, re.I) and len(c) < 60}
                    if "company" in head and len(head) >= 2:
                        cols = head                # a header row (repeated on later pages too)
                        continue
                    if not cols or len(cells) <= cols["company"]:
                        continue
                    row = {k: cells[i] for k, i in cols.items() if i < len(cells) and cells[i]}
                    name = row.get("company", "")
                    if len(name) < 3 or re.fullmatch(r"[\d.\s]+", name):
                        continue
                    row["city"] = "Chennai"
                    rows.append(row)
    return rows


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


def month_searches(db: Session) -> int:
    """Google searches made by all runs since the 1st of this month (IST)."""
    from zoneinfo import ZoneInfo

    from sqlalchemy import func

    from app.models.sales import SalesCollectRun

    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return int(db.query(func.coalesce(func.sum(SalesCollectRun.searches), 0)).filter(SalesCollectRun.created_at >= start).scalar() or 0)


def mark_stale(db: Session) -> None:
    """A run still 'running' long after it started died with a restart."""
    from app.models.sales import SalesCollectRun

    cutoff = datetime.now(timezone.utc) - STALE_AFTER
    for r in db.query(SalesCollectRun).filter(SalesCollectRun.status == "running").all():
        started = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        if started < cutoff:
            r.status, r.error, r.finished_at = "failed", "Stopped (the server restarted during the run).", datetime.now(timezone.utc)
    db.commit()


def _tell_starter(db: Session, run_id: str) -> None:
    """A phone notification to whoever started the run (app/core/sales_push.py). Never raises."""
    try:
        from app.core import sales_push

        run = db.get(SalesCollectRun, run_id)
        if run is None or not run.started_by_id or not sales_push.configured():
            return
        if run.status == "done":
            body = f"{run.added} new leads, details filled on {run.updated}."
        else:
            body = (run.error or "It stopped.")[:200]
        sales_push.notify(db, [run.started_by_id], "Collecting agent finished" if run.status == "done"
                          else "Collecting agent stopped", body, "/sales/import", f"collect-{run.id}")
    except Exception:  # noqa: BLE001
        log.exception("sales collector notification failed")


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
        if "google" in (run.sources or []):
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
            note(f"Google Maps: {run.searches} searches, {len(rows)} customs / logistics businesses in Chennai.")
        if "osm" in (run.sources or []):
            before = len(rows)
            for el in fetch_osm(client):
                row = osm_to_row(el)
                if row:
                    rows.setdefault(f"osm:{el.get('type')}/{el.get('id')}", row)
            run.found = len(rows)
            note(f"OpenStreetMap: {len(rows) - before} businesses.")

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
        _tell_starter(db, run_id)
        db.close()
