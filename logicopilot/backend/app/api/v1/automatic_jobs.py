"""Automatic jobs (app/core/automatic_jobs.py) - SaaS Admin only, read only.

  GET /automatic-jobs     everything Cargora runs by itself: its time, last run, next run, status
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core import automatic_jobs
from app.core.deps import get_db, require_role
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/automatic-jobs", tags=["automatic jobs"])


@router.get("")
def list_automatic_jobs(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    return automatic_jobs.all_jobs(db)
