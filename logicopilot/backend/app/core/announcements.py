"""What's New announcements, read from files.

Each announcement is one Markdown file in logicopilot/docs/announcements/ (format:
docs/announcements/README.md). They ship with the code - written in the repo, reviewed like any
commit, live on SIT first and on production with the normal cherry-pick - so there is no admin
screen for them. Only who has seen what is stored (app/models/announcement_seen.py).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ANN_DIR = Path(__file__).resolve().parents[3] / "docs" / "announcements"
IST = ZoneInfo("Asia/Kolkata")
# How long an announcement stays in the list (and its button highlight lasts) when it gives no
# "until" date.
DEFAULT_DAYS = 30
_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})-[a-z0-9-]+\.md$")

_cache: dict = {"stamp": None, "items": []}


def today() -> date:
    return datetime.now(IST).date()


def _list(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


def _role(v: str) -> str:
    return v.strip().lower().replace(" ", "_").replace("-", "_")


def _parse(path: Path) -> dict | None:
    m = _FILE.match(path.name)
    if not m:
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    meta: dict[str, str] = {}
    body = text
    fm = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if fm:
        for line in fm.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip('"').strip("'")
        body = fm.group(2)
    try:
        start = date.fromisoformat(meta.get("date") or m.group(1))
    except ValueError:
        start = date.fromisoformat(m.group(1))
    try:
        until = date.fromisoformat(meta["until"]) if meta.get("until") else start + timedelta(days=DEFAULT_DAYS)
    except ValueError:
        until = start + timedelta(days=DEFAULT_DAYS)
    return {
        "key": path.stem,
        "title": meta.get("title") or path.stem,
        "subtitle": meta.get("subtitle") or "",
        "icon": meta.get("icon") or "",
        "type": "major" if (meta.get("type") or "").lower() == "major" else "minor",
        "date": start.isoformat(),
        "until": until.isoformat(),
        "roles": [_role(r) for r in _list(meta.get("roles", "")) if _role(r) not in ("everyone", "all")],
        "customers": [c.lower() for c in _list(meta.get("customers", "")) if c.lower() not in ("everyone", "all")],
        "highlight": meta.get("highlight") or "",
        "link": meta.get("link") or "",
        "image": meta.get("image") or "",
        "body": body.strip(),
    }


def all_announcements() -> list[dict]:
    """Every announcement file, newest first. Re-read only when a file changes (a deploy)."""
    if not ANN_DIR.exists():
        return []
    files = sorted(p for p in ANN_DIR.glob("*.md") if _FILE.match(p.name))
    stamp = tuple((p.name, p.stat().st_mtime) for p in files)
    if stamp != _cache["stamp"]:
        items = [a for a in (_parse(p) for p in files) if a]
        items.sort(key=lambda a: (a["date"], a["key"]), reverse=True)
        _cache["stamp"], _cache["items"] = stamp, items
    return _cache["items"]


def for_user(role: str, tenant_name: str | None, see_all: bool = False) -> list[dict]:
    """The announcements live today that this person is in the audience for.

    customers matches when the customer's name contains the given text ("4S" matches "4S
    Logistics"); roles are the login roles (operator, manager, tenant_admin, ...). A login with no
    customer (Axiora staff) sees only announcements with no customers line; see_all (Super Admin)
    sees every live one, to check what customers will see.
    """
    now = today().isoformat()
    name = (tenant_name or "").lower()
    out = []
    for a in all_announcements():
        if not (a["date"] <= now <= a["until"]):
            continue
        if not see_all:
            if a["roles"] and _role(role) not in a["roles"]:
                continue
            if a["customers"] and not (name and any(c in name for c in a["customers"])):
                continue
        out.append(a)
    return out
