"""The tracking database: its own engine, session and declarative Base (never the host's)."""
from __future__ import annotations

import threading

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from tracking import config


class Base(DeclarativeBase):
    pass


_engine = None
_factory = None
_lock = threading.Lock()


def reset() -> None:
    global _engine, _factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = _factory = None


def engine():
    global _engine, _factory
    if _engine is not None:
        return _engine
    with _lock:
        if _engine is None:
            url = config.database_url()
            if not url:
                return None
            kw = {"pool_pre_ping": True}
            if url.startswith("sqlite"):
                from sqlalchemy.pool import StaticPool

                kw = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
            _engine = create_engine(url, **kw)
            _factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def ready() -> tuple[bool, str]:
    e = engine()
    if e is None:
        return False, "Container tracking is not set up on this server (no tracking database)."
    try:
        with e.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        return False, f"The tracking database cannot be reached: {type(exc).__name__}"
    try:
        with e.connect() as c:
            c.execute(text("SELECT 1 FROM tenant_settings LIMIT 1"))
    except Exception:  # noqa: BLE001
        return False, "The tracking database is not migrated yet (run the tracking migrations - deploy.sh does it)."
    return True, ""


def session() -> Session:
    if engine() is None:
        raise RuntimeError("tracking database not configured")
    return _factory()
