"""Sea or Air, Import or Export: a pre-alert goes to the template of the shipment it is about.

A mailbox tied to one template made that kind of job out of everything it received. Several people's mail rules
send every pre-alert to the Air Import mailbox, so a bill of lading became an Air Import job (RD-0031): JOB-7565A4,
JOB-A0858E, JOB-E8EE66, JOB-570B0D, MAA/SI/04359 - five in December 2026, one entered in the ERP by hand since.

Read before the job is made, from what costs nothing - the attachments' own text and the subject:
  * sea or air: a bill of lading FORM and no air waybill form is sea, and the other way round (awb_charges tells the
    forms by their printed boxes, never by the words "bill of lading" alone). When no form can be read - a scan - the
    subject decides, and only when it names one of the two and nothing of the other;
  * import or export: the Indian port printed under the form's loading or discharge box, or on DHL's house waybill
    the two stations printed one under the other.
Not sure means no change. The job goes to the template with the same name but for that word ("4S - Air Import" ->
"4S - Sea Import"). A template for both ("Sea/Air Export Pharma") has no such sister: it keeps sea and air alike, but
an import on it goes to the customer's one Air Import / Sea Import template (JOB-AAFE08, 30 Dec 2026: Singapore to
Bangalore, sent to the ERP as an export and refused).
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from app.core.awb_charges import is_waybill_page
from app.models.template_group import TemplateGroup

logger = logging.getLogger(__name__)

PAGES_A_FILE = 15
PAGES_A_MAIL = 60

_MODE = re.compile(r"^(Sea|Air) (Import|Export)$", re.IGNORECASE)

# "LAIRD TECHNOLOGIES (SEA) PTE" is South East Asia and a "high sea sale" is a kind of sale, on air shipments too.
_NOT_SEA = re.compile(r"\(\s*sea\s*\)|high[\s-]*seas?\b(?:\s*sales?)?", re.IGNORECASE)
_SEA = re.compile(r"(?<![a-z])(?:sea|ocean|lcl|fcl|vessel)(?![a-z])", re.IGNORECASE)
_AIR = re.compile(r"(?<![a-z])(?:air|airway|airways|airfreight|[hm]?awb|flight|flt)(?![a-z])", re.IGNORECASE)

_INDIA = (r"(?:chennai|madras|ennore|kamarajar|kattupalli|nhava\s*sheva|jnpt|mumbai|bombay|mundra|kolkata|calcutta|cochin|kochi|"
          r"tuticorin|thoothukudi|visakhapatnam|vizag|hazira|kandla|pipavav|krishnapatnam|bangalore|bengaluru|"
          r"hyderabad|new delhi|delhi|ahmedabad|coimbatore|trichy|tiruchirappalli)")
_LOADS = re.compile(r"(?:port of loading|airport of departure)[^\n]{0,60}\n?[^\n]{0,40}?\b" + _INDIA + r"\b", re.IGNORECASE)
_LANDS = re.compile(r"(?:port of discharge|airport of destination)[^\n]{0,60}\n?[^\n]{0,40}?\b" + _INDIA + r"\b",
                    re.IGNORECASE)


# DHL Global Forwarding's house waybill: both labels first, then both places (a flight line may stand between).
_STATIONS = re.compile(r"origin station\s*\n\s*destination station[^\n]*\n(?:[^\n]*\bflight\b[^\n]*\n)*"
                       r"[^\S\n]*(?P<origin>[A-Za-z][^\n]*)\n[^\S\n]*(?P<destination>[A-Za-z][^\n]*)", re.IGNORECASE)
_INDIAN = re.compile(rf"\b{_INDIA}\b", re.IGNORECASE)


def _stations(page: str) -> tuple[bool, bool]:
    """(loaded in India, lands in India) by the two stations of a house waybill."""
    m = _STATIONS.search(page)
    return (bool(_INDIAN.search(m["origin"])), bool(_INDIAN.search(m["destination"]))) if m else (False, False)


def pages_of(files: list[tuple[str, bytes]]) -> list[str]:
    """The text the PDFs carry themselves - no OCR, so a scan gives nothing."""
    import fitz

    out: list[str] = []
    for name, blob in files:
        if not name.lower().endswith(".pdf") or len(out) >= PAGES_A_MAIL:
            continue
        try:
            with fitz.open(stream=blob, filetype="pdf") as doc:
                for i in range(min(PAGES_A_FILE, len(doc), PAGES_A_MAIL - len(out))):
                    out.append(doc[i].get_text())
        except Exception:  # noqa: BLE001 - a damaged or locked file only proves nothing
            logger.info("shipment kind: %s could not be opened", name)
    return out


def transport(pages: list[str], subject: str) -> tuple[str | None, str]:
    """("Sea" / "Air" / None, why)."""
    sea = any(is_waybill_page(p, "SEA IMPORT") for p in pages)
    air = any(is_waybill_page(p, "AIR IMPORT") for p in pages)
    if sea != air:
        return ("Sea", "a bill of lading is attached") if sea else ("Air", "an air waybill is attached")
    if sea and air:
        return None, ""
    line = _NOT_SEA.sub(" ", subject or "")
    s, a = _SEA.search(line), _AIR.search(line)
    if bool(s) == bool(a):
        return None, ""
    return ("Sea" if s else "Air"), f'the subject says "{(s or a).group(0)}"'


def direction(pages: list[str]) -> tuple[str | None, str]:
    """("Import" / "Export" / None, why)."""
    forms = [p for p in pages if is_waybill_page(p, "SEA IMPORT") or is_waybill_page(p, "AIR IMPORT")]
    stations = [_stations(p) for p in forms]
    out = any(_LOADS.search(p) for p in forms) or any(o for o, _ in stations)
    home = any(_LANDS.search(p) for p in forms) or any(h for _, h in stations)
    if out == home:
        return None, ""
    return ("Export", "it is loaded in India") if out else ("Import", "it is discharged in India")


def _swap(name: str, old: str, new: str) -> str | None:
    """The name with its one word `old` made `new`; None when it is not there exactly once."""
    word = re.compile(rf"(?<![a-z]){old}(?![a-z])", re.IGNORECASE)
    if len(word.findall(name)) != 1 or re.search(rf"(?<![a-z]){new}(?![a-z])", name, re.IGNORECASE):
        return None
    return word.sub(new, name)


def _takes_both(group: TemplateGroup) -> bool:
    """A template for sea and air shipments alike, by its name ("Sea/Air Export Pharma")."""
    return all(re.search(rf"(?<![a-z]){w}(?![a-z])", group.name or "", re.IGNORECASE) for w in ("sea", "air"))


def sister(db: Session, group: TemplateGroup, mode: str) -> TemplateGroup | None:
    """The same customer's template for `mode` ("Sea Import"), or None."""
    was = _MODE.match((group.mode or "").strip())
    if not was:
        return None
    name: str | None = group.name or ""
    for old, new in zip(was.groups(), mode.split()):
        if name and old.lower() != new.lower():
            name = _swap(name, old, new)
    if not name:
        return None

    def plain(s: str | None) -> str:
        return " ".join((s or "").split()).lower()

    found = [g for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == group.tenant_id).all()
             if plain(g.name) == plain(name) and plain(g.mode) == plain(mode)]
    return found[0] if len(found) == 1 else None


def only_one(db: Session, group: TemplateGroup, mode: str) -> TemplateGroup | None:
    """The customer's one template for `mode`; None when there is none, or a choice between several."""
    found = [g for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == group.tenant_id).all()
             if " ".join((g.mode or "").split()).lower() == mode.lower()]
    return found[0] if len(found) == 1 else None


def right_template(db: Session, group: TemplateGroup, files: list[tuple[str, bytes]],
                   subject: str) -> tuple[TemplateGroup, str] | None:
    """(template, why) when this mail belongs to another template than its mailbox's; None = leave it.
    Never raises: a mail that cannot be judged stays where it came in."""
    try:
        was = _MODE.match((group.mode or "").strip())
        if not was:
            return None
        pages = pages_of(files)
        by, why = transport(pages, subject)
        way, why_way = direction(pages)
        mode = f"{by or was.group(1).title()} {way or was.group(2).title()}"
        if mode.lower() == group.mode.strip().lower():
            return None
        target = sister(db, group, mode)
        if target is None and by and way and way.lower() != was.group(2).lower() and _takes_both(group):
            target = only_one(db, group, mode)
        # Excel is read by sheet or not at all, and that was settled when the attachments were picked up.
        if target is None or (target.excel_mode or "") != (group.excel_mode or ""):
            return None
        said = [w for w, new, old in ((why, by, was.group(1)), (why_way, way, was.group(2)))
                if new and new.lower() != old.lower()]
        return target, f"{mode}, not {group.mode}: " + " and ".join(said)
    except Exception:  # noqa: BLE001
        logger.exception("could not tell the kind of shipment")
        return None
