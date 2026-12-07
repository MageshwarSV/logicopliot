"""What every site reader returns, and the date helpers they share.

A reader is split in two so the hard part is testable without the internet:
  navigation  open the site, search, take the raw values off the page (Playwright, sync API)
  parse_*     raw values -> ReaderResult (plain functions, tested with real-shaped inputs)

result status:
  found    the site had data - events carries what it said
  not_yet  the site answered but has nothing for this container yet (check again later)
  error    the site could not be read this time (blocked, timeout, changed page) - retry with backoff
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
EMPTY = {"", "n.a.", "n/a", "na", "-", "null", "none", "n.a", "nil"}


@dataclass
class ReadEvent:
    event_type: str                     # IGM | INWARD | PORT_IN | PORT_OUT | CFS_IN | CFS_OUT
    event_at: datetime | None = None
    igm_no: str = ""
    igm_date: datetime | None = None
    line_no: str = ""
    cfs_code: str = ""
    terminal: str = ""


@dataclass
class ReaderResult:
    site: str
    status: str                         # found | not_yet | error
    events: list[ReadEvent] = field(default_factory=list)
    found_port: str = ""                # ICEGATE: the port / terminal where the IGM was found
    error: str = ""
    raw: dict = field(default_factory=dict)

    @classmethod
    def error_(cls, site: str, msg: str) -> "ReaderResult":
        return cls(site=site, status="error", error=msg[:500])


def clean(v) -> str:
    s = " ".join(str(v or "").split())
    return "" if s.lower() in EMPTY else s


_FORMATS = ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d %b %Y %H:%M", "%d %b %Y",
            "%d-%m-%Y %I:%M:%S %p", "%d %b %Y %I:%M %p")


def parse_dt(v) -> datetime | None:
    """A site date (India time unless it says otherwise) -> aware UTC datetime, or None."""
    s = clean(v)
    if not s:
        return None
    s = re.sub(r"\s*IST\s*$", "", s, flags=re.I).strip()
    for fmt in _FORMATS:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST).astimezone(timezone.utc)
        except ValueError:
            continue
    return None
