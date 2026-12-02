"""The phone apps (Cargora Manager, Cargora Support) stay signed in until the user taps Log
out. They were on the website's 60-minute idle session, so a manager who opened the app
twice a week met the login screen every time. Their refresh token - and only theirs - now
lasts settings.app_refresh_token_expire_days, and keeps that lifetime across rotations."""
from datetime import datetime, timedelta, timezone

from app.core.config import get_settings
from app.core.security import create_refresh_token, decode_token
from app.models.refresh_token import RefreshToken
from app.models.user import SUPER_ADMIN
from tests.conftest import DEFAULT_PASSWORD, login, make_user


def _days_left(raw: str) -> float:
    exp = datetime.fromtimestamp(decode_token(raw)["exp"], tz=timezone.utc)
    return (exp - datetime.now(timezone.utc)).total_seconds() / 86400


def _app_login(client, email):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": DEFAULT_PASSWORD, "token_response": True},
    )
    assert r.status_code == 200
    client.cookies.clear()  # a phone posts the token in the body, never the cookie
    return r.json()["tokens"]


def test_app_login_gets_the_long_session(client, db_session):
    days = get_settings().app_refresh_token_expire_days
    make_user(db_session, role=SUPER_ADMIN, email="app-long@example.com")
    tokens = _app_login(client, "app-long@example.com")
    assert _days_left(tokens["refresh_token"]) > days - 1
    assert tokens["refresh_expires_in"] == days * 86400
    stored = db_session.query(RefreshToken).one()
    expires_at = stored.expires_at.replace(tzinfo=stored.expires_at.tzinfo or timezone.utc)
    assert expires_at > datetime.now(timezone.utc) + timedelta(days=days - 1)


def test_app_session_keeps_its_lifetime_when_rotated(client, db_session):
    days = get_settings().app_refresh_token_expire_days
    make_user(db_session, role=SUPER_ADMIN, email="app-rotate@example.com")
    raw = _app_login(client, "app-rotate@example.com")["refresh_token"]
    # Renew three times in a row, the way an app does over weeks of use.
    for _ in range(3):
        r = client.post("/api/v1/auth/refresh", json={"refresh_token": raw, "token_response": True})
        assert r.status_code == 200
        client.cookies.clear()
        raw = r.json()["tokens"]["refresh_token"]
        assert decode_token(raw).get("app") is True
        assert _days_left(raw) > days - 1


def test_an_installed_app_on_the_old_60_minute_token_is_upgraded_on_renewal(client, db_session):
    days = get_settings().app_refresh_token_expire_days
    user = make_user(db_session, role=SUPER_ADMIN, email="app-old@example.com")
    raw, jti, expires_at = create_refresh_token(user_id=user.id)  # old style: no "app" claim
    from app.core.security import hash_token
    db_session.add(RefreshToken(user_id=user.id, jti=jti, token_hash=hash_token(raw), expires_at=expires_at))
    db_session.commit()
    assert _days_left(raw) < 1
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": raw, "token_response": True})
    assert r.status_code == 200
    assert _days_left(r.json()["tokens"]["refresh_token"]) > days - 1


def test_the_website_keeps_its_60_minute_idle_session(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="web@example.com")
    login(client, "web@example.com")
    assert _days_left(client.cookies.get("refresh_token")) < 1
    assert client.post("/api/v1/auth/refresh").status_code == 200
    assert _days_left(client.cookies.get("refresh_token")) < 1


def test_logout_still_ends_an_app_session(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="app-out@example.com")
    tokens = _app_login(client, "app-out@example.com")
    assert client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"], "token_response": True})
    assert r.status_code == 401
