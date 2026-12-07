"""Alembic environment for the `tracking` database."""
from __future__ import annotations

import os
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine

from tracking import models  # noqa: F401 - registers the tables
from tracking.db import Base


def _url() -> str:
    url = (os.environ.get("TRACKING_DATABASE_URL") or "").strip()
    if url:
        return url
    env = Path(__file__).resolve().parents[3] / "backend" / ".env"     # logicopilot/backend/.env
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("TRACKING_DATABASE_URL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("TRACKING_DATABASE_URL is not set")


def run() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=Base.metadata, version_table="tracking_alembic_version")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=Base.metadata, literal_binds=True, version_table="tracking_alembic_version")
    with context.begin_transaction():
        context.run_migrations()
else:
    run()
