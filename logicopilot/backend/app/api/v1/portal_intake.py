"""Super Admin > Mail intake > Portals: customers that put their pre-alerts on their own web portal. The login, what to
take and where it goes; the codes of a login typed by a person; and the list of requests looked at. The work itself:
app/core/portal_intake.py. Super Admin only - it holds portal passwords, which go in and never come back out."""
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.core.portal_intake import end_login
from app.models.connected_mailbox import ConnectedMailbox
from app.models.mail_intake import CHECK_EVERY_CHOICES
from app.models.portal_intake import PORTAL_KINDS, PORTAL_MODES, TRANSPORT, PortalShipment, PortalSource
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/portal-intake", tags=["portal intake"])


class PortalIn(BaseModel):
    """Every field is optional on a change; the create call checks what it needs."""
    name: str | None = Field(None, max_length=255)
    kind: str | None = None
    url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=500)
    custom_house: str | None = Field(None, max_length=20)
    transport: str | None = None
    destination_mailbox_id: str | None = None
    mode: str | None = None
    check_every_minutes: int | None = None
    start_from: datetime | None = None

    @field_validator("name", "url", "username", "custom_house")
    @classmethod
    def _filled(cls, v):
        if v is not None and not v.strip():
            raise ValueError("This cannot be empty.")
        return v.strip() if v is not None else None

    @field_validator("url")
    @classmethod
    def _https(cls, v):
        if v is not None and (urlsplit(v).scheme != "https" or not urlsplit(v).hostname):
            raise ValueError("Give the portal's full address, starting with https://")
        return v

    @field_validator("custom_house")
    @classmethod
    def _upper(cls, v):
        return v.upper() if v is not None else None

    @field_validator("kind", "transport", "mode", "check_every_minutes")
    @classmethod
    def _known(cls, v, info):
        allowed = {"kind": tuple(PORTAL_KINDS), "transport": tuple(TRANSPORT), "mode": PORTAL_MODES,
                   "check_every_minutes": CHECK_EVERY_CHOICES}[info.field_name]
        if v is not None and v not in allowed:
            raise ValueError(f"Must be one of {', '.join(str(a) for a in allowed)}.")
        return v

    @field_validator("start_from")
    @classmethod
    def _zone(cls, v):
        return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


class PortalCreate(PortalIn):
    tenant_id: str


class PortalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    tenant_id: str
    tenant_name: str | None = None
    name: str
    kind: str
    url: str
    username: str
    custom_house: str
    transport: str
    destination_mailbox_id: str
    destination_email: str | None = None
    mode: str
    check_every_minutes: int
    start_from: datetime
    status: str
    status_note: str
    live_since: datetime | None
    login_step: str
    captcha_png: str | None
    answer_waiting: bool = False
    last_check_at: datetime | None
    last_error: str | None


class ShipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    request_no: str
    applied_at: datetime | None
    house_bill: str
    supplier: str
    subject: str
    files: list[str]
    decision: str
    note: str
    sent_at: datetime | None
    updated_at: datetime


class AnswerIn(BaseModel):
    text: str = Field(min_length=1, max_length=20)


def _out(db: Session, s: PortalSource) -> PortalOut:
    out = PortalOut.model_validate(s)
    t, box = db.get(Tenant, s.tenant_id), db.get(ConnectedMailbox, s.destination_mailbox_id)
    out.tenant_name, out.destination_email = t.name if t else None, box.email if box else None
    out.answer_waiting = bool(s.answer_encrypted)
    return out


def _bad(detail: str, code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _get(db: Session, source_id: str) -> PortalSource:
    s = db.get(PortalSource, source_id)
    if s is None:
        raise _bad("Portal not found", status.HTTP_404_NOT_FOUND)
    return s


def _check_box(db: Session, tenant_id: str, mailbox_id: str, transport: str) -> None:
    """The customer's own mailbox, with a template of the same shipment type."""
    from app.api.v1.mail_intake import _box_type

    box = db.get(ConnectedMailbox, mailbox_id)
    if box is None:
        raise _bad("Cargora mailbox not found", status.HTTP_404_NOT_FOUND)
    if box.tenant_id != tenant_id:
        raise _bad("That Cargora mailbox belongs to another customer.")
    got, want = _box_type(db, box), TRANSPORT[transport]
    if got != want:
        raise _bad(f"This portal brings {want}, but {box.email} is {'a ' + got + ' mailbox' if got else 'without a template'}.")


@router.get("", response_model=list[PortalOut])
def list_portals(tenant_id: str | None = None, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    q = db.query(PortalSource)
    if tenant_id:
        q = q.filter(PortalSource.tenant_id == tenant_id)
    return [_out(db, s) for s in q.order_by(PortalSource.name).all()]


@router.post("", response_model=PortalOut, status_code=status.HTTP_201_CREATED)
def add_portal(body: PortalCreate, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Always starts in Watch only, and never takes anything from before `start_from` (now, when none is given)."""
    missing = [n for n in ("name", "url", "username", "password", "custom_house", "destination_mailbox_id") if not getattr(body, n)]
    if missing:
        raise _bad(f"Missing: {', '.join(missing).replace('_', ' ')}.")
    if db.get(Tenant, body.tenant_id) is None:
        raise _bad("Customer not found", status.HTTP_404_NOT_FOUND)
    transport = body.transport or "S"
    _check_box(db, body.tenant_id, body.destination_mailbox_id, transport)
    s = PortalSource(tenant_id=body.tenant_id, name=body.name, kind=body.kind or "foxconn", url=body.url, username=body.username,
                     password_encrypted=encrypt_secret(body.password), custom_house=body.custom_house, transport=transport,
                     destination_mailbox_id=body.destination_mailbox_id, mode="paused" if body.mode == "paused" else "watch",
                     check_every_minutes=body.check_every_minutes or 5, start_from=body.start_from or datetime.now(timezone.utc),
                     status_note="Press Log in.")
    db.add(s)
    db.commit()
    return _out(db, s)


@router.patch("/{source_id}", response_model=PortalOut)
def change_portal(source_id: str, body: PortalIn, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    given = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    password = given.pop("password", None)
    if {"destination_mailbox_id", "transport"} & given.keys():
        _check_box(db, s.tenant_id, given.get("destination_mailbox_id", s.destination_mailbox_id), given.get("transport", s.transport))
    new_login = bool(password) or any(k in given and given[k] != getattr(s, k) for k in ("url", "username"))
    if any(k in given and given[k] != getattr(s, k) for k in ("start_from", "custom_house", "transport")):
        # what was too old by the last start time is looked at again
        db.query(PortalShipment).filter(PortalShipment.source_id == s.id, PortalShipment.decision == "old").delete()
        s.last_check_at = None
    for k, v in given.items():
        setattr(s, k, v)
    if password:
        s.password_encrypted = encrypt_secret(password)
    if new_login:
        s.session_encrypted = None
        end_login(s, "The login was changed. Press Log in.")
    db.commit()
    return _out(db, s)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_portal(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    db.query(PortalShipment).filter(PortalShipment.source_id == s.id).delete()
    db.delete(s)
    db.commit()


@router.post("/{source_id}/login", response_model=PortalOut)
def start_login(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Opens the portal's login page on the server; the picture code follows within a few seconds. Also gives a new picture."""
    s = _get(db, source_id)
    if s.mode == "paused":
        raise _bad("This portal is off. Switch it to Watch only first.")
    s.login_step, s.login_step_at, s.captcha_png, s.answer_encrypted = "start", datetime.now(timezone.utc), None, None
    s.status, s.status_note = "logging_in", "Opening the portal's login page."
    db.commit()
    return _out(db, s)


@router.post("/{source_id}/answer", response_model=PortalOut)
def answer_login(source_id: str, body: AnswerIn, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    if s.login_step not in ("captcha", "code"):
        raise _bad("No code is asked for now. Press Log in.")
    s.answer_encrypted = encrypt_secret(body.text.strip())
    db.commit()
    return _out(db, s)


@router.post("/{source_id}/cancel-login", response_model=PortalOut)
def cancel_login(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    if s.login_step:
        end_login(s, "Login stopped.")
        db.commit()
    return _out(db, s)


@router.get("/{source_id}/shipments", response_model=list[ShipmentOut])
def list_shipments(source_id: str, limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db),
                   _: User = Depends(require_role(SUPER_ADMIN))):
    _get(db, source_id)
    return (db.query(PortalShipment).filter(PortalShipment.source_id == source_id, PortalShipment.decision != "old")
            .order_by(PortalShipment.applied_at.desc().nullslast(), PortalShipment.request_no.desc()).limit(limit).all())


@router.post("/{source_id}/shipments/{shipment_id}/send", response_model=ShipmentOut)
def send_shipment(source_id: str, shipment_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Send this one at the next check, whatever the mode. One already sent is never sent again."""
    s = _get(db, source_id)
    row = db.get(PortalShipment, shipment_id)
    if row is None or row.source_id != s.id:
        raise _bad("Shipment not found", status.HTTP_404_NOT_FOUND)
    if row.decision == "sent":
        raise _bad("It is already sent.")
    if s.status != "live" or s.mode == "paused":
        raise _bad("The portal is not logged in.")
    from app.core.mail_intake import is_on

    if not is_on(db):
        raise _bad("Automatic forwarding is switched off at the top of Mail intake.")
    row.decision, row.note, row.attempts = "queued", "Will be sent at the next check.", 0
    s.last_check_at = None                 # the next check is now
    db.commit()
    return row
