import re
from dataclasses import dataclass
from typing import Generator, Type, TypeVar

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Query, Session

from app.core.security import TokenType, decode_token
from app.db.session import SessionLocal
from app.models.user import ADMIN, DEVELOPER, GK2, MANAGER, OPERATOR, SALES, SAAS_FINANCE, SUPER_ADMIN, SUPPORT, User

ACCESS_TOKEN_COOKIE = "access_token"
REFRESH_TOKEN_COOKIE = "refresh_token"
# Job Buddy's job window opened in a browser where SOMEBODY ELSE is signed in to the website: the
# window carries the extension's person in this header (POST /auth/window), and nobody else's cookie
# is touched. Only the website's own code can send it; it holds an ordinary access token.
WINDOW_HEADER = "x-cargora-window"

ModelT = TypeVar("ModelT")


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _bearer_token(request: Request) -> str | None:
    """`Authorization: Bearer <jwt>`, or None if the header is absent or malformed.

    The native Manager app's only way in. React Native has no cookie jar that survives the
    app being closed, so the app keeps its own token and presents it here instead.

    Read only AFTER the cookie (see get_current_user), never instead of it: every browser
    request keeps behaving exactly as it did, because the web app does not send this header
    and its httpOnly cookie still wins where both somehow appear. A malformed header returns
    None rather than raising, so a client that sends rubbish gets the same plain "Not
    authenticated" as one that sends nothing - there is no way to tell, from the outside,
    whether a token was rejected for its shape or its contents.
    """
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return value.strip() or None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = (request.headers.get(WINDOW_HEADER) or request.cookies.get(ACCESS_TOKEN_COOKIE)
             or _bearer_token(request))
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    if payload.get("type") != TokenType.ACCESS.value:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")

    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    # A customer switched off by the Super Admin (Tenants > Disable): every one of its users is
    # out, including anyone still holding a session from before.
    if user.tenant_id and user.tenant is not None and not user.tenant.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your company's Cargora account is switched off. Contact Axiora support.")

    return user


# What Production Support may READ through an Admin-readable endpoint: the job pages only
# (job detail, documents, history, ERP Excel, the template lookups a job screen uses) and the
# customer names. Never the user list, settings, templates or billing - those keep their own
# role checks.
_SUPPORT_READ_PREFIXES = ("/api/v1/jobs", "/api/v1/available-groups", "/api/v1/template-groups/",
                          "/api/v1/tenants")


def _support_may_read(request: Request, roles: tuple) -> bool:
    if ADMIN not in roles or request.method not in ("GET", "HEAD"):
        return False
    path = request.url.path
    return any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/")
               for p in _SUPPORT_READ_PREFIXES)


# Production Support fixes any customer's job as its operator would (2026-12-22): every job
# change an OPERATOR may make is open to it, on any customer, in any stage - except deleting
# the job, changing who it is assigned to, and printing it in the customer's office. Each
# change writes a history line (app/core/support_changes.py).
_SUPPORT_FIX_PREFIXES = ("/api/v1/jobs/", "/api/v1/job-field-values/")
_SUPPORT_NEVER = (
    ("DELETE", re.compile(r"^/api/v1/jobs/[^/]+$")),
    ("PATCH", re.compile(r"^/api/v1/jobs/[^/]+/assign$")),
    ("POST", re.compile(r"^/api/v1/jobs/[^/]+/print$")),
)


def _support_may_fix(request: Request, roles: tuple) -> bool:
    if OPERATOR not in roles or request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    path = request.url.path
    if not path.startswith(_SUPPORT_FIX_PREFIXES):
        return False
    return not any(request.method == m and rx.match(path) for m, rx in _SUPPORT_NEVER)


def _support_fix(request: Request, db: Session, user: User) -> User:
    from app.core import support_changes

    support_changes.note_request(db, request, user)
    return user


def require_role(*roles: str):
    def dependency(request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> User:
        # Production Support reads a job exactly as an Admin (cross-tenant, jobs only) does -
        # see _SUPPORT_READ_PREFIXES - and changes one as its operator does (_support_may_fix).
        if user.role == SUPPORT and _support_may_read(request, roles):
            return user
        if user.role == SUPPORT and user.role not in roles and _support_may_fix(request, roles):
            return _support_fix(request, db, user)
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user

    return dependency


def require_write_access(*roles: str):
    """Same role check as require_role, for use on WRITE endpoints only. Additionally: a
    Tenant Admin can lock their operator/gk2/manager users to read-only on the "Masters" page
    (Tenant.role_write_enabled). Since 2026-12-06 a Manager works jobs like Gate Keeper 1, so
    the Manager follows the same switch (it used to be read-only always). A missing tenant, a
    missing key, or a null column all mean read-and-write, so this is a no-op for every
    tenant that existed before the setting did. Every other role passed in `roles` is
    unaffected — only OPERATOR/GK2/MANAGER are ever checked against the flag."""
    def dependency(request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> User:
        # Production Support: every job change its operator may make (see _support_may_fix).
        if user.role == SUPPORT and user.role not in roles and _support_may_fix(request, roles):
            return _support_fix(request, db, user)
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        if user.role in (OPERATOR, GK2, MANAGER):
            write_enabled = True
            if user.user_type_id is not None and user.user_type is not None:
                # A custom type's own Write rule replaces the tenant-wide default for its
                # base role — that granularity is the whole point of creating one instead of
                # using Gate Keeper 1/2 directly.
                write_enabled = user.user_type.write_enabled
            elif user.tenant is not None and user.tenant.role_write_enabled:
                write_enabled = user.tenant.role_write_enabled.get(user.role, True)
            if not write_enabled:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your account is set to read-only by your Tenant Admin.",
                )
        return user

    return dependency


@dataclass
class TenantScope:
    tenant_id: str | None
    is_super_admin: bool


def get_tenant_scope(
    user: User = Depends(get_current_user),
    tenant_id: str | None = None,
) -> TenantScope:
    """Super admins, admins, and SaaS Finance are unrestricted (optionally narrowed via
    ?tenant_id=, which is how the jobs list's tenant-filter dropdown works); everyone else
    is forced to their own tenant regardless of what's passed in.

    is_super_admin is deliberately not renamed to something broader: it drives query SCOPE
    only (which tenant's rows a query may touch). It grants no endpoint by itself — an admin
    (or saas_finance) reaches exactly the routes that name it in their own
    require_role(...), same as any other role. See app/models/user.py for why these roles
    have no tenant_id to fall back on.
    """
    if user.role in (SALES, DEVELOPER):
        # A sales / developer login has no tenant - an unscoped query would show EVERY customer's
        # rows. Sales sees the sales portal only (app/api/v1/sales.py), a developer the
        # Requirements & Defects list only (app/api/v1/support_items.py); neither asks for a scope.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
    if user.role in (SUPER_ADMIN, ADMIN, SAAS_FINANCE, SUPPORT):
        return TenantScope(tenant_id=tenant_id, is_super_admin=True)
    return TenantScope(tenant_id=user.tenant_id, is_super_admin=False)


def scoped_query(db: Session, model: Type[ModelT], scope: TenantScope) -> Query:
    """The single tenant-filtering choke point — every tenant-scoped route must go through
    this instead of hand-written `.filter(tenant_id==...)` so isolation can't be forgotten."""
    query = db.query(model)
    if scope.tenant_id is not None:
        query = query.filter(model.tenant_id == scope.tenant_id)
    return query
