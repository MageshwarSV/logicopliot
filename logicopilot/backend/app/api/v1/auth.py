from datetime import datetime, timezone

import jwt
import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE, get_current_user, get_db
from app.core.security import (
    TokenType,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import GK2, MANAGER, OPERATOR, SALES, SUPER_ADMIN, TENANT_ADMIN, User
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    RefreshRequest,
    TokenPair,
    WindowRequest,
)
from app.schemas.user import UserOut

# Every response here must carry the SAME derived/renamed fields the user list endpoint
# already gets right (modes <- assigned_modes, user_type_name, assigned_operator_ids,
# mail_connected) - UserOut.model_validate(user) alone only auto-maps same-named columns, so
# a bare call here was silently leaving the CURRENT session's own user object with modes=None
# and user_type_name=None regardless of its real assigned_modes/user_type, while every OTHER
# user (fetched through GET /users, which already calls this) had them correctly populated.
# Found live: a filter comparing "my own modes" against another user's real modes always
# compared against an empty set on my own side.
from app.api.v1.users import _user_out

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()

AUTH_COOKIE_PATH = "/api/v1/auth"


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str, long: bool = False) -> None:
    """long: the refresh cookie of Sales on a phone's home screen (LoginRequest.phone_app)."""
    response.set_cookie(
        ACCESS_TOKEN_COOKIE,
        access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        REFRESH_TOKEN_COOKIE,
        refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.app_refresh_token_expire_days * 86400 if long else settings.refresh_token_expire_minutes * 60,
        path=AUTH_COOKIE_PATH,
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_TOKEN_COOKIE, path="/")
    response.delete_cookie(REFRESH_TOKEN_COOKIE, path=AUTH_COOKIE_PATH)


def _token_pair(access_token: str, raw_refresh: str, app: bool = False) -> TokenPair:
    """The same two tokens the cookies carry, handed to a client that cannot store cookies.

    Nothing new is minted here and nothing extra is granted: a Bearer access token is the
    identical JWT, checked by the identical code path (decode_token in get_current_user), and
    it expires on the identical clock. The only difference is where the client keeps it.
    """
    return TokenPair(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
        refresh_expires_in=(
            settings.app_refresh_token_expire_days * 86400
            if app
            else settings.refresh_token_expire_minutes * 60
        ),
    )


def _issue_tokens(db: Session, user: User, response: Response | None, app: bool = False,
                  long_cookie: bool = False) -> tuple[str, str]:
    """Mints a token pair, persists the refresh token, sets the cookies, and returns the raw
    pair so a caller can ALSO hand it back in the body. Cookies are still set either way -
    they cost a native client nothing (it ignores them) and leave the web untouched."""
    access_token = create_access_token(user_id=user.id, role=user.role, tenant_id=user.tenant_id)
    raw_refresh, jti, expires_at = create_refresh_token(user_id=user.id, app=app)
    db.add(
        RefreshToken(
            user_id=user.id,
            jti=jti,
            token_hash=hash_token(raw_refresh),
            expires_at=expires_at,
        )
    )
    db.commit()
    if response is not None:        # None: a job window's own sign-in, which leaves the cookies alone
        _set_auth_cookies(response, access_token, raw_refresh, long=long_cookie)
    return access_token, raw_refresh


def _refuse_blocked(db: Session, user: User) -> None:
    """The account rules of a sign-in, after the password: raises 401 with the reason."""
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is disabled")
    if user.tenant_id and user.tenant is not None and not user.tenant.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your company's Cargora account is switched off. Contact Axiora support.")
    # An operator/GK2/manager's own account can be active while the tenant that manages them
    # has nobody left to do it - every one of that tenant's own Tenant Admin accounts disabled.
    # Blocked here rather than left to work: a tenant with no active admin has no one to
    # reassign/approve/unblock these users' jobs if something goes wrong, and no one to turn
    # access back off for someone who should have lost it. Fine as long as at least ONE tenant
    # admin for this tenant is still active - this is about a tenant with NONE left, not about
    # which specific admin happened to create this user.
    if user.role in (OPERATOR, GK2, MANAGER) and user.tenant_id:
        has_active_admin = db.query(User).filter(
            User.tenant_id == user.tenant_id,
            User.role == TENANT_ADMIN,
            User.is_active.is_(True),
        ).first() is not None
        if not has_active_admin:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your tenant's admin account is disabled. Contact support to regain access.",
            )


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    _refuse_blocked(db, user)

    user.last_login_at = datetime.now(timezone.utc)
    db.add(user)
    # token_response is only ever sent by the phone apps, so it is also what earns the
    # long-lived app session (config.app_refresh_token_expire_days).
    # Sales on a phone's home screen earns it too, but in the cookie: page scripts still never see it.
    home_screen = payload.phone_app and user.role == SALES and not payload.token_response
    access_token, raw_refresh = _issue_tokens(db, user, response, app=payload.token_response or home_screen,
                                              long_cookie=home_screen)

    return LoginResponse(
        user=_user_out(user),
        tokens=(
            _token_pair(access_token, raw_refresh, app=True) if payload.token_response else None
        ),
    )


# A refresh token is rotated the instant it is used, so two TABS that both notice the access
# token has expired at the same moment each present the same still-valid token: the first
# rotates it, the second lands a few hundred milliseconds later and finds it already revoked.
# That is a race, not theft - and treating it as theft killed every session the user had.
# Found in the UAT token table: 11 tokens revoked in a single instant on 15 Oct, 10 on 13 Oct,
# and dozens of smaller bursts. This app opens each job in its OWN TAB, so several tabs per
# operator is simply how it is used, not an edge case.
#
# A genuinely stolen token still trips the full family revocation: it is either replayed long
# after it was rotated (outside this window), or it carries no replacement at all because a
# logout or an earlier family kill revoked it - neither can pass the checks below.
#
# BROWSER ONLY, deliberately. This applies to a token presented in the COOKIE; a token sent in
# the request BODY is the native app's (see refresh's own comment on the cookie-then-body
# order), and a phone has no second tab to race with. There is no race to forgive there, so
# the app keeps the original, strict rule: the second use of a rotated token is theft, full
# stop - which is exactly what test_a_replayed_app_refresh_token_is_rejected_like_any_other
# pins down.
_ROTATION_GRACE_SECONDS = 30


def _revoke_token_family(db: Session, user_id: str) -> None:
    """Reused refresh token = theft signal. Kill every session for this user."""
    now = datetime.now(timezone.utc)
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    ).update({"revoked_at": now})
    db.commit()


@router.post("/refresh", response_model=LoginResponse)
def refresh(
    request: Request,
    response: Response,
    # NOT named `payload`: the decoded JWT below already owns that name in this function, and
    # shadowing it here made `payload.token_response` read a dict that has no such key.
    body: RefreshRequest | None = None,
    db: Session = Depends(get_db),
) -> LoginResponse:
    # Cookie first, body second - the web keeps posting no body at all and is unaffected. The
    # app has no cookie, so it sends the token it was given at login. Rotation, reuse
    # detection and family revocation below are shared by both: a stolen app token is killed
    # by exactly the same check that kills a stolen browser one.
    window = body is not None and body.window
    cookie_token = None if window else request.cookies.get(REFRESH_TOKEN_COOKIE)
    raw_token = cookie_token or (body.refresh_token if body else None)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    try:
        payload = decode_token(raw_token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    if payload.get("type") != TokenType.REFRESH.value:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")

    stored = db.query(RefreshToken).filter(RefreshToken.jti == payload.get("jti")).first()
    if stored is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token not recognized")

    user_id = payload.get("sub")

    now = datetime.now(timezone.utc)
    rotation_race = False
    if stored.revoked_at is not None:
        # Postgres hands this back tz-aware; the sqlite test harness does not. Compare in UTC
        # either way rather than letting a naive value raise mid-request.
        revoked_at = stored.revoked_at
        if revoked_at.tzinfo is None:
            revoked_at = revoked_at.replace(tzinfo=timezone.utc)
        if (
            cookie_token is not None
            and stored.replaced_by_jti is not None
            and (now - revoked_at).total_seconds() <= _ROTATION_GRACE_SECONDS
        ):
            # Another tab rotated this very token a moment ago - see _ROTATION_GRACE_SECONDS.
            # Hand this tab its own fresh pair instead of killing the user's sessions. The
            # replacement the other tab received cannot be handed back (only its hash is
            # kept), so a new one is minted below and the original rotation chain is left
            # exactly as it is.
            rotation_race = True
        else:
            # Used/rotated long ago, or revoked by a logout or an earlier family kill — reuse
            # means theft. Nuke every active session for this user rather than trust it.
            _revoke_token_family(db, user_id)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token reuse detected")

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    # Rotate: revoke the presented token, issue a fresh pair.
    new_access_token = create_access_token(user_id=user.id, role=user.role, tenant_id=user.tenant_id)
    # An app session stays an app session across rotations. A token issued before the "app"
    # claim existed (installed apps on the 60-minute session) is upgraded on its next renewal,
    # because the apps - and only the apps - post token_response=true here.
    app_session = bool(payload.get("app")) or (body is not None and body.token_response and not window)
    new_raw_refresh, new_jti, new_expires_at = create_refresh_token(user_id=user.id, app=app_session)

    if not rotation_race:
        stored.revoked_at = now
        stored.replaced_by_jti = new_jti
        db.add(stored)
    db.add(
        RefreshToken(
            user_id=user.id,
            jti=new_jti,
            token_hash=hash_token(new_raw_refresh),
            expires_at=new_expires_at,
        )
    )
    db.commit()

    # the same long cookie again for Sales on a home screen; the phone apps keep their token themselves
    if not window:
        _set_auth_cookies(response, new_access_token, new_raw_refresh,
                          long=app_session and user.role == SALES and not (body is not None and body.token_response))
    return LoginResponse(
        user=_user_out(user),
        tokens=(
            _token_pair(new_access_token, new_raw_refresh, app=app_session)
            if body is not None and body.token_response
            else None
        ),
    )


def _browser_signed_in(request: Request, db: Session) -> str | None:
    """The id of who is signed in to Cargora in this browser (a live access or refresh cookie), or None."""
    for name, kind in ((ACCESS_TOKEN_COOKIE, TokenType.ACCESS), (REFRESH_TOKEN_COOKIE, TokenType.REFRESH)):
        try:
            payload = decode_token(request.cookies.get(name) or "")
        except jwt.PyJWTError:
            continue
        user = db.get(User, payload.get("sub"))
        if payload.get("type") != kind.value or user is None or not user.is_active:
            continue
        if kind is TokenType.ACCESS or db.query(RefreshToken).filter(
                RefreshToken.jti == payload.get("jti"), RefreshToken.revoked_at.is_(None)).first():
            return user.id
    return None


def _use_once(db: Session, payload: dict) -> bool:
    """Spend a one-time link. One UPDATE, so two requests with the same link can never both get in."""
    used = db.query(RefreshToken).filter(
        RefreshToken.jti == payload.get("jti"), RefreshToken.revoked_at.is_(None),
    ).update({"revoked_at": datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return bool(used)


@router.get("/open-job", include_in_schema=False)
def open_job(request: Request, t: str = "", db: Session = Depends(get_db)) -> RedirectResponse:
    """Job Buddy's "Open in Cargora" (POST /ext/open-link made the link): signs this browser in as the
    person of the extension and goes to the job. A browser where somebody is already signed in keeps that
    sign-in; a job window of ANOTHER person then signs in by itself (POST /auth/window). A used,
    old or wrong link only leads to the job page, which then asks for the login."""
    try:
        payload = decode_token(t)
    except jwt.PyJWTError:
        return RedirectResponse("/login", status_code=303)
    if payload.get("type") != TokenType.OPEN_JOB.value:
        return RedirectResponse("/login", status_code=303)
    page = "fix" if payload.get("page") == "fix" else "jobs"
    to_job = RedirectResponse(f"/{page}/{payload.get('job')}", status_code=303)
    to_job.headers["Referrer-Policy"] = "no-referrer"
    to_job.headers["Cache-Control"] = "no-store"
    signed_in = _browser_signed_in(request, db)
    if page == "fix" and signed_in and signed_in != payload.get("sub"):
        # Not spent here: the window hands it back. After "#", so it is never sent or logged as an address.
        to_job.headers["Location"] = f"/fix/{payload.get('job')}#w={t}"
        return to_job
    if not _use_once(db, payload) or signed_in:
        return to_job
    user = db.get(User, payload.get("sub"))
    if user is None:
        return to_job
    try:
        _refuse_blocked(db, user)
    except HTTPException:
        return to_job
    user.last_login_at = datetime.now(timezone.utc)
    _issue_tokens(db, user, to_job)
    return to_job


@router.post("/window", response_model=LoginResponse)
def window_sign_in(body: WindowRequest, db: Session = Depends(get_db)) -> LoginResponse:
    """A job window's sign-in as the person of the extension, while the browser stays signed in as somebody
    else (29 Dec 2026: Job Buddy signed in as a Tenant Admin, the website as a Super Admin - the window opened
    as the Super Admin, without Fix and Retry). Sets no cookie. The link works once, within a minute."""
    wrong = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Open the job again from Job Buddy.")
    try:
        payload = decode_token(body.t)
    except jwt.PyJWTError:
        raise wrong
    if payload.get("type") != TokenType.OPEN_JOB.value or payload.get("page") != "fix" or not _use_once(db, payload):
        raise wrong
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise wrong
    _refuse_blocked(db, user)
    user.last_login_at = datetime.now(timezone.utc)
    access_token, raw_refresh = _issue_tokens(db, user, None)
    return LoginResponse(user=_user_out(user), tokens=_token_pair(access_token, raw_refresh))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    # `body`, not `payload`, for the same shadowing reason as refresh above.
    body: LogoutRequest | None = None,
    db: Session = Depends(get_db),
) -> None:
    # Same cookie-then-body order as refresh. Without this the app could only forget its token
    # locally, leaving the refresh token valid server-side until it expired on its own.
    raw_token = request.cookies.get(REFRESH_TOKEN_COOKIE) or (body.refresh_token if body else None)
    if raw_token:
        try:
            payload = decode_token(raw_token)
            stored = db.query(RefreshToken).filter(RefreshToken.jti == payload.get("jti")).first()
            if stored is not None and stored.revoked_at is None:
                stored.revoked_at = datetime.now(timezone.utc)
                db.add(stored)
                db.commit()
        except jwt.PyJWTError:
            pass  # Already-invalid token — nothing to revoke, just clear cookies below.

    _clear_auth_cookies(response)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(user)


@router.post("/change-password", response_model=UserOut)
def change_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UserOut:
    """Every role reaches this the same way: the forced one-time popup after an admin-chosen
    password (see User.must_change_password), or a voluntary change from Settings at any other
    time - both are the same action (the user proving they still know their current password,
    then picking their own), so there is exactly one endpoint for it."""
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
    user.hashed_password = hash_password(payload.new_password)
    user.must_change_password = False
    db.add(user)
    db.commit()
    db.refresh(user)
    return _user_out(user)


# ---------------------------------------------------------------------------
# Self-service profile: name, phone, photo (the sidebar's Profile page)
# ---------------------------------------------------------------------------

class ProfileUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None


# Digits with the usual separators, optional leading +: "+91 98400 12345", "044-2345 6789".
_PHONE_CHARS = re.compile(r"\+?[0-9][0-9 ()\-]*")


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UserOut:
    """Edit your OWN name and phone. Email and role are not here on purpose: those are what an
    admin issued the account with, and changing them is an admin action (Users & Access)."""
    data = payload.model_dump(exclude_unset=True)
    if "full_name" in data:
        name = " ".join((data["full_name"] or "").split())
        if not name:
            raise HTTPException(status_code=422, detail="Name cannot be empty.")
        if len(name) > 255:
            raise HTTPException(status_code=422, detail="Name is too long (255 characters at most).")
        user.full_name = name
    if "phone" in data:
        phone = " ".join((data["phone"] or "").split())
        if phone:
            digits = sum(c.isdigit() for c in phone)
            if not _PHONE_CHARS.fullmatch(phone) or not 7 <= digits <= 15 or len(phone) > 30:
                raise HTTPException(
                    status_code=422,
                    detail="Enter a valid phone number: 7 to 15 digits, optionally starting with +.")
        user.phone = phone or None
    db.add(user)
    db.commit()
    db.refresh(user)
    return _user_out(user)


AVATAR_MAX_BYTES = 2 * 1024 * 1024
_AVATAR_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}


def _avatar_kind(head: bytes) -> str | None:
    """The image type from the file's own first bytes, never from its name or the browser's
    claimed content type - either of those can say "png" about anything."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def _avatar_file(rel: str) -> Path:
    return Path(get_settings().uploads_dir) / rel


def _remove_avatar_file(rel: str | None) -> None:
    if not rel:
        return
    try:
        _avatar_file(rel).unlink(missing_ok=True)
    except OSError:
        pass  # a leftover file is harmless; the row no longer points at it


@router.post("/me/avatar", response_model=UserOut)
def upload_avatar(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UserOut:
    """Set your OWN profile photo: PNG, JPG or WEBP, 2 MB at most. Replaces any previous one."""
    content = file.file.read(AVATAR_MAX_BYTES + 1)
    if not content:
        raise HTTPException(status_code=422, detail="That file is empty.")
    if len(content) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="The photo must be 2 MB or smaller.")
    kind = _avatar_kind(content[:16])
    if kind is None:
        raise HTTPException(status_code=422, detail="Upload a PNG, JPG or WEBP image.")
    rel = f"avatars/{user.id}-{int(time.time() * 1000)}.{kind}"
    path = _avatar_file(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    old = user.avatar_path
    user.avatar_path = rel
    db.add(user)
    db.commit()
    db.refresh(user)
    if old != rel:
        _remove_avatar_file(old)
    return _user_out(user)


@router.delete("/me/avatar", response_model=UserOut)
def delete_avatar(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UserOut:
    old = user.avatar_path
    user.avatar_path = None
    db.add(user)
    db.commit()
    db.refresh(user)
    _remove_avatar_file(old)
    return _user_out(user)


@router.get("/avatar/{user_id}")
def get_avatar(
    user_id: str,
    db: Session = Depends(get_db),
    viewer: User = Depends(get_current_user),
) -> FileResponse:
    """A user's photo, for anyone signed in to the same tenant (a Super Admin sees any). Not
    found rather than forbidden for anyone else, so the endpoint doesn't confirm who exists."""
    target = db.get(User, user_id)
    if (
        target is None
        or not target.avatar_path
        or (viewer.role != SUPER_ADMIN and viewer.tenant_id != target.tenant_id)
    ):
        raise HTTPException(status_code=404, detail="No photo")
    path = _avatar_file(target.avatar_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No photo")
    kind = path.suffix.lstrip(".")
    return FileResponse(
        path, media_type=_AVATAR_TYPES.get(kind, "application/octet-stream"),
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
