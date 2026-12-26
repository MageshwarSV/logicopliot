"""Super Admin > Mail intake > Portals: customers that put their pre-alerts on their own web portal. The login, what to
take and where it goes; the codes of a login typed by a person; and the list of requests looked at. The work itself:
app/core/portal_intake.py. Super Admin only - it holds portal passwords, which go in and never come back out."""
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.core.portal_intake import active_routes, end_login
from app.models.connected_mailbox import ConnectedMailbox
from app.models.mail_intake import CHECK_EVERY_CHOICES
from app.models.portal_intake import PORTAL_KINDS, PORTAL_MODES, SHIPMENT_TYPES, PortalRoute, PortalShipment, PortalSource
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/portal-intake", tags=["portal intake"])


class RouteIn(BaseModel):
    """One shipment type at one custom house. With `id` it changes that one, without it a new one is added."""
    id: str | None = None
    shipment_type: str
    custom_house: str = Field(min_length=1, max_length=20)
    destination_mailbox_id: str
    start_from: datetime | None = None

    @field_validator("shipment_type")
    @classmethod
    def _known(cls, v):
        if v not in SHIPMENT_TYPES:
            raise ValueError(f"Must be one of {', '.join(SHIPMENT_TYPES)}.")
        return v

    @field_validator("custom_house")
    @classmethod
    def _upper(cls, v):
        if not v.strip():
            raise ValueError("Give the custom house, for example INMAA1.")
        return v.strip().upper()

    @field_validator("start_from")
    @classmethod
    def _zone(cls, v):
        return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


class RouteMode(BaseModel):
    mode: Literal[PORTAL_MODES]


class PortalIn(BaseModel):
    """Every field is optional on a change; the create call checks what it needs."""
    name: str | None = Field(None, max_length=255)
    kind: str | None = None
    url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=500)
    check_every_minutes: int | None = None
    # The mailbox that gets the login code; "" takes it away again.
    code_email: str | None = Field(None, max_length=255)
    code_app_password: str | None = Field(None, max_length=500)
    routes: list[RouteIn] | None = Field(None, max_length=50)

    @field_validator("name", "url", "username")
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

    @field_validator("kind", "check_every_minutes")
    @classmethod
    def _known(cls, v, info):
        allowed = {"kind": tuple(PORTAL_KINDS), "check_every_minutes": CHECK_EVERY_CHOICES}[info.field_name]
        if v is not None and v not in allowed:
            raise ValueError(f"Must be one of {', '.join(str(a) for a in allowed)}.")
        return v

    @field_validator("routes")
    @classmethod
    def _once(cls, v):
        if v is not None and not v:
            raise ValueError("Add at least one shipment type.")
        pairs = [(r.shipment_type, r.custom_house) for r in v or []]
        for p in pairs:
            if pairs.count(p) > 1:
                raise ValueError(f"{p[0]} at {p[1]} is there twice.")
        return v


class PortalCreate(PortalIn):
    tenant_id: str


class RouteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    shipment_type: str
    custom_house: str
    destination_mailbox_id: str
    destination_email: str | None = None
    mode: str
    start_from: datetime


class PortalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    tenant_id: str
    tenant_name: str | None = None
    name: str
    kind: str
    url: str
    username: str
    check_every_minutes: int
    code_email: str
    routes: list[RouteOut] = []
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
    shipment_type: str
    custom_house: str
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
    t = db.get(Tenant, s.tenant_id)
    out.tenant_name, out.answer_waiting = t.name if t else None, bool(s.answer_encrypted)
    for r in _routes(db, s):
        box = db.get(ConnectedMailbox, r.destination_mailbox_id)
        out.routes.append(RouteOut.model_validate(r).model_copy(update={"destination_email": box.email if box else None}))
    return out


def _routes(db: Session, s: PortalSource) -> list[PortalRoute]:
    return db.query(PortalRoute).filter(PortalRoute.source_id == s.id).order_by(PortalRoute.created_at, PortalRoute.id).all()


def _bad(detail: str, code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _get(db: Session, source_id: str) -> PortalSource:
    s = db.get(PortalSource, source_id)
    if s is None:
        raise _bad("Portal not found", status.HTTP_404_NOT_FOUND)
    return s


def _check_box(db: Session, tenant_id: str, mailbox_id: str, want: str) -> None:
    """The customer's own mailbox, with a template of the same shipment type."""
    from app.api.v1.mail_intake import _box_type

    box = db.get(ConnectedMailbox, mailbox_id)
    if box is None:
        raise _bad("Cargora mailbox not found", status.HTTP_404_NOT_FOUND)
    if box.tenant_id != tenant_id:
        raise _bad("That Cargora mailbox belongs to another customer.")
    got = _box_type(db, box)
    if got != want:
        raise _bad(f"This is for {want}, but {box.email} is {'a ' + got + ' mailbox' if got else 'without a template'}.")


def _shipments_of(db: Session, s: PortalSource, r: PortalRoute):
    return db.query(PortalShipment).filter(PortalShipment.source_id == s.id, PortalShipment.shipment_type == r.shipment_type,
                                           PortalShipment.custom_house == r.custom_house)


def _unqueue(db: Session, s: PortalSource, r: PortalRoute) -> None:
    """Send was pressed, but this type is now off or gone: the shipment goes back to the list."""
    _shipments_of(db, s, r).filter(PortalShipment.decision == "queued").update(
        {"decision": "watch", "note": "Not sent: this shipment type was switched off."})


def _save_routes(db: Session, s: PortalSource, wanted: list[RouteIn]) -> None:
    """The portal's shipment types become exactly `wanted`. A new one starts in Watch only, and so does one that now
    takes another shipment type or custom house; what was sent before is never sent again."""
    have = {r.id: r for r in _routes(db, s)}
    unknown = [w for w in wanted if w.id and w.id not in have]
    if unknown:
        raise _bad("A shipment type of this portal was removed meanwhile. Open Edit again.")
    for w in wanted:
        _check_box(db, s.tenant_id, w.destination_mailbox_id, w.shipment_type)
    for gone in [r for i, r in have.items() if i not in {w.id for w in wanted}]:
        _unqueue(db, s, gone)
        db.delete(gone)
    for w in wanted:
        r = have.get(w.id) if w.id else None
        if r is None:
            r = PortalRoute(source_id=s.id, mode="watch", start_from=w.start_from or datetime.now(timezone.utc))
            db.add(r)
        elif (r.shipment_type, r.custom_house) != (w.shipment_type, w.custom_house):
            _unqueue(db, s, r)
            r.mode = "watch"
        r.shipment_type, r.custom_house, r.destination_mailbox_id = w.shipment_type, w.custom_house, w.destination_mailbox_id
        r.start_from = w.start_from or r.start_from
        # what was too old by the last start time is looked at again
        _shipments_of(db, s, r).filter(PortalShipment.decision == "old").delete()
    s.last_check_at = None


def _save_code_mailbox(s: PortalSource, address: str | None, app_password: str | None) -> None:
    """Signed in to before it is saved, so a wrong app password shows now and not in the middle of a login."""
    from app.api.v1.users import _detect_and_verify_mailbox, _normalize_app_password

    if address is None and not app_password:
        return
    address = (s.code_email if address is None else address).strip().lower()
    if not address:
        s.code_email, s.code_host, s.code_password_encrypted = "", "", None
        return
    if not app_password:
        if address == s.code_email:
            return
        raise _bad(f"Give the app password of {address}.")
    pw = _normalize_app_password(app_password)
    _, host = _detect_and_verify_mailbox(address, pw)
    s.code_email, s.code_host, s.code_password_encrypted = address, host, encrypt_secret(pw)


@router.get("", response_model=list[PortalOut])
def list_portals(tenant_id: str | None = None, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    q = db.query(PortalSource)
    if tenant_id:
        q = q.filter(PortalSource.tenant_id == tenant_id)
    return [_out(db, s) for s in q.order_by(PortalSource.name).all()]


@router.post("", response_model=PortalOut, status_code=status.HTTP_201_CREATED)
def add_portal(body: PortalCreate, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Every type starts in Watch only, and never takes anything from before `start_from` (now, when none is given)."""
    missing = [n for n in ("name", "url", "username", "password", "routes") if not getattr(body, n)]
    if missing:
        raise _bad(f"Missing: {', '.join(missing).replace('routes', 'shipment type')}.")
    if db.get(Tenant, body.tenant_id) is None:
        raise _bad("Customer not found", status.HTTP_404_NOT_FOUND)
    s = PortalSource(tenant_id=body.tenant_id, name=body.name, kind=body.kind or "foxconn", url=body.url, username=body.username,
                     password_encrypted=encrypt_secret(body.password), check_every_minutes=body.check_every_minutes or 5,
                     status_note="Press Log in.")
    _save_code_mailbox(s, body.code_email, body.code_app_password)
    db.add(s)
    db.flush()
    _save_routes(db, s, body.routes)
    db.commit()
    return _out(db, s)


@router.patch("/{source_id}", response_model=PortalOut)
def change_portal(source_id: str, body: PortalIn, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    given = {k: v for k, v in body.model_dump(exclude_unset=True, exclude={"routes", "code_email", "code_app_password"}).items() if v is not None}
    password = given.pop("password", None)
    new_login = bool(password) or any(k in given and given[k] != getattr(s, k) for k in ("url", "username"))
    _save_code_mailbox(s, body.code_email, body.code_app_password)
    if body.routes is not None:
        _save_routes(db, s, body.routes)
    for k, v in given.items():
        setattr(s, k, v)
    if password:
        s.password_encrypted = encrypt_secret(password)
    if new_login:
        s.session_encrypted = None
        end_login(s, "The login was changed. Press Log in.")
    db.commit()
    return _out(db, s)


@router.patch("/{source_id}/routes/{route_id}", response_model=PortalOut)
def change_mode(source_id: str, route_id: str, body: RouteMode, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Watch only, On or Off for one shipment type; the others stay as they are."""
    s, r = _get(db, source_id), db.get(PortalRoute, route_id)
    if r is None or r.source_id != s.id:
        raise _bad("Shipment type not found", status.HTTP_404_NOT_FOUND)
    if body.mode == "paused":
        _unqueue(db, s, r)
    r.mode = body.mode
    db.commit()
    return _out(db, s)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_portal(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    s = _get(db, source_id)
    for m in (PortalShipment, PortalRoute):
        db.query(m).filter(m.source_id == s.id).delete()
    db.delete(s)
    db.commit()


@router.post("/{source_id}/login", response_model=PortalOut)
def start_login(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Opens the portal's login page on the server; the picture code follows within a few seconds. Also gives a new picture."""
    s = _get(db, source_id)
    if not active_routes(db, s):
        raise _bad("Every shipment type of this portal is off. Switch one to Watch only first.")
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
    if s.status != "live":
        raise _bad("The portal is not logged in.")
    if not any((r.shipment_type, r.custom_house) == (row.shipment_type, row.custom_house) for r in active_routes(db, s)):
        raise _bad(f"{row.shipment_type} at {row.custom_house} is off or removed on this portal.")
    from app.core.mail_intake import is_on

    if not is_on(db):
        raise _bad("Automatic forwarding is switched off at the top of Mail intake.")
    row.decision, row.note, row.attempts = "queued", "Will be sent at the next check.", 0
    s.last_check_at = None                 # the next check is now
    db.commit()
    return row
