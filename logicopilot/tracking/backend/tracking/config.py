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


def env_value(key: str) -> str:
    """A setting from the environment, else from the host's settings file (logicopilot/backend/.env) -
    for the worker and migrations, which run outside the host process."""
    v = (os.environ.get(key) or "").strip()
    if v:
        return v
    from pathlib import Path

    env = Path(__file__).resolve().parents[3] / "backend" / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""
