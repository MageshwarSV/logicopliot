"""Cargora as the host of the Container Tracking module (logicopilot/tracking/backend/tracking).

The module never imports Cargora; Cargora registers this adapter (who is calling, customer names) and
mounts the module's API under /api/v1. The module's database is its own (TRACKING_DATABASE_URL, the
`tracking` database) - empty = "not set up", nothing else in Cargora changes.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from fastapi import Depends, FastAPI

logger = logging.getLogger(__name__)
_PKG_DIR = Path(__file__).resolve().parents[3] / "tracking" / "backend"     # logicopilot/tracking/backend


def _import_tracking():
    if str(_PKG_DIR) not in sys.path:
        sys.path.insert(0, str(_PKG_DIR))
    import tracking  # noqa: F401

    return tracking


def _principal(user=None):
    from app.models.user import SUPER_ADMIN, TENANT_ADMIN
    from tracking.host import Principal

    return Principal(user_id=user.id, name=user.full_name or user.email, tenant_id=user.tenant_id,
                     is_platform_admin=user.role == SUPER_ADMIN, can_manage=user.role == TENANT_ADMIN)


def mount(app: FastAPI, prefix: str = "/api/v1") -> bool:
    try:
        _import_tracking()
    except Exception:  # noqa: BLE001 - the module missing must never stop Cargora starting
        logger.exception("Container tracking module not found - not mounted")
        return False
    from app.core.config import get_settings
    from app.core.deps import get_current_user
    from tracking import config as tconfig, host as thost
    from tracking.api import build_router

    tconfig.configure(get_settings().tracking_database_url)

    def principal(user=Depends(get_current_user)):
        return _principal(user)

    def tenant_name(tid: str) -> str:
        from app.db.session import SessionLocal
        from app.models.tenant import Tenant

        with SessionLocal() as db:
            t = db.get(Tenant, tid)
            return t.name if t else tid

    thost.register(thost.Host(principal_dependency=principal, tenant_name=tenant_name))
    app.include_router(build_router(), prefix=prefix)
    return True
