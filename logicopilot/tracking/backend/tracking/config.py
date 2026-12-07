"""Settings. The host passes the database URL at startup (configure); standalone, the environment
variable TRACKING_DATABASE_URL is read. Empty = the module is "not set up" and does nothing."""
from __future__ import annotations

import os

_url: str | None = None


def configure(database_url: str | None) -> None:
    global _url
    _url = (database_url or "").strip() or None
    from tracking import db

    db.reset()


def database_url() -> str | None:
    return _url or (os.environ.get("TRACKING_DATABASE_URL") or "").strip() or None
