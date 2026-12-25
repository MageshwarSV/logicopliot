"""SaaS Admin > ERP Script Management > Spare login - see app/core/spare_login.py."""
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import spare_login
from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.core.system_settings import get_system_settings
from app.models.erp_branch_session import ErpBranchSession
from app.models.erp_script import ErpScript
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/erp-spare-login", tags=["erp spare login"])


class ReadsWithIn(BaseModel):
    reads_with: Literal["branch", "spare"]


class SpareLoginIn(BaseModel):
    url: str
    username: str
    branch: str = ""
    # Empty = keep the saved one (only while the address and the user ID stay the same).
    password: str = ""


@router.get("")
def read(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    out = spare_login.view(get_system_settings(db))
    if out["source"] == "none":                  # the form starts with the address the branch logins use
        script = (db.query(ErpScript.url).join(ErpBranchSession, ErpBranchSession.login_script_id == ErpScript.id)
                  .order_by(ErpBranchSession.branch).first())
        out["url"] = (script[0] if script else "") or ""
    return out


@router.put("")
def save(payload: SpareLoginIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = get_system_settings(db)
    url, name = payload.url.strip(), payload.username.strip()
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise HTTPException(400, "Enter the ERP login page's full address, starting with https://")
    if not name:
        raise HTTPException(400, "Enter the ERP user ID.")
    # The ERP keeps one session per user: a branch's own user would be logged out by every read.
    for bs in db.query(ErpBranchSession).all():
        if (bs.username or "").strip().casefold() == name.casefold():
            raise HTTPException(400, f"{name} is the {bs.branch} branch login. The spare login needs its own ERP user.")
    now = spare_login.view(row)
    same = now["source"] == "saved" and now["url"] == url and now["username"] == name
    if not payload.password and not (same and now["has_password"]):
        raise HTTPException(400, "Enter the password.")
    if payload.password:
        row.erp_spare_login_password_encrypted = encrypt_secret(payload.password)
    row.erp_spare_login = {"reads_with": now["reads_with"], "url": url, "user": name, "branch": payload.branch.strip(), "by": user.full_name or user.email,
                           "at": datetime.now(timezone.utc).isoformat()}
    spare_login.request_check(row)
    db.commit()
    return spare_login.view(row)


@router.put("/reads-with")
def reads_with(payload: ReadsWithIn, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Which login the daily reads use - see app/core/branch_reads.py."""
    row = get_system_settings(db)
    row.erp_spare_login = {**(row.erp_spare_login or {}), "reads_with": payload.reads_with}
    db.commit()
    return spare_login.view(row)


@router.post("/check")
def check(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = get_system_settings(db)
    if spare_login.view(row)["source"] == "none":
        raise HTTPException(400, "Save the login first.")
    if spare_login.check_state(row).get("status") not in spare_login.BUSY:
        spare_login.request_check(row)
        db.commit()
    return spare_login.view(row)
