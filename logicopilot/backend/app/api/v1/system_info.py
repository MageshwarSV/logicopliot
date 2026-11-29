"""Build and runtime facts for the Super Admin dashboard (2026-11-29) - what the core product
engineering team needs at a glance: which commit and database migration this server runs, its
process role, which AI models / engines are in use, and the queue / worker switches.

Names and plain values only - never a key, password or token.
"""
from __future__ import annotations

import platform
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/system-info", tags=["system info"])


@router.get("")
def system_info(db: Session = Depends(get_db), _u: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.core.config import get_settings
    from app.core.knowledge import _git
    from app.core.process_role import role

    s = get_settings()
    head = (_git("log", "-1", "--format=%h|%cI|%an|%s") or "").strip().split("|", 3)
    branch = (_git("rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    try:
        migration = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # noqa: BLE001 - a database without alembic (tests, local SQLite)
        db.rollback()
        migration = None
    try:
        from app.core.system_settings import get_extraction_engine

        engine = get_extraction_engine(db)
    except Exception:  # noqa: BLE001
        db.rollback()
        engine = None
    return {
        "build": {
            "commit": head[0] if len(head) == 4 else None,
            "committed_at": head[1] if len(head) == 4 else None,
            "author": head[2] if len(head) == 4 else None,
            "subject": head[3] if len(head) == 4 else None,
            "branch": branch or None,
        },
        "migration": migration,
        "process_role": role(),
        "ai": {
            "openai_model": s.openai_model,
            "vision_engine_model": s.vision_engine_model,
            "extraction_engine": engine,
            "ocr_engine": getattr(s, "ocr_engine", None),
        },
        "switches": {
            "mail_queue": bool(getattr(s, "mail_queue", False)),
            "extract_queue": bool(getattr(s, "extract_queue", False)),
            "pipeline_v2": bool(getattr(s, "pipeline_v2", False)),
            "parallel_extract_workers": getattr(s, "parallel_extract_workers", None),
            "parallel_ocr_workers": getattr(s, "parallel_ocr_workers", None),
            "redis": bool(getattr(s, "redis_url", "")),
        },
        "python": platform.python_version(),
        "server_time": datetime.now(timezone.utc).isoformat(),
    }
