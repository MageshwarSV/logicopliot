import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.deps import get_db
from app.core.security import hash_password
from app.db.base import Base
from app.main import app
from app.models.tenant import Tenant
from app.models.user import User


@pytest.fixture(autouse=True)
def _reset_openai_key_pool():
    """app.core.openai_pool keeps its pool in plain process memory (by design - see its own
    module docstring: every OpenAI call site needs this with no `db` session of its own).
    That memory is NOT scoped to a test's own throwaway database the way db_session is, so a
    test that adds a pooled key would otherwise leak it into every test that runs after it
    in the same pytest process. Reset to pristine ("never loaded") before and after every
    single test, regardless of whether that test touches the pool at all."""
    import app.core.openai_pool as _pool_module

    _pool_module._pools = {}
    _pool_module._cooldowns.clear()
    _pool_module._rr_indices = {}
    _pool_module._tenant_modes = {}
    yield
    _pool_module._pools = {}
    _pool_module._cooldowns.clear()
    _pool_module._rr_indices = {}
    _pool_module._tenant_modes = {}


@pytest.fixture(autouse=True)
def _reset_ai_wait():
    """app.core.email_puller keeps "the AI service is down, hold off" in process memory (see
    AI_DOWN_WAIT_MINUTES). Like the key pool above it is not scoped to a test's own database:
    one test simulating an outage would leave every later test's mail held instead of read."""
    from app.core import email_puller as _puller

    _puller.clear_ai_wait()
    yield
    _puller.clear_ai_wait()


@pytest.fixture(autouse=True)
def _no_skill_wording_thread():
    """app.core.skill_text fills skill wording on a background thread with the app's own database
    session - never inside a test (its tests call skill_text.write / fill directly)."""
    from app.core import skill_text

    skill_text.AUTO = False
    yield


@pytest.fixture()
def test_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, autoflush=False, autocommit=False)


@pytest.fixture()
def db_session(session_factory):
    session = session_factory()
    yield session
    session.close()


@pytest.fixture()
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        # Mirrors the real frontend's axios client, which always sends this header
        # (see main.py's CSRF-mitigation middleware for mutating requests).
        test_client.headers.update({"X-Requested-With": "XMLHttpRequest"})
        yield test_client
    app.dependency_overrides.clear()


DEFAULT_PASSWORD = "TestPass123"


def make_tenant(db_session, name="Test Tenant", **kwargs) -> Tenant:
    tenant = Tenant(name=name, **kwargs)
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


def make_user(
    db_session,
    *,
    role: str,
    tenant: Tenant | None = None,
    email: str | None = None,
    password: str = DEFAULT_PASSWORD,
    full_name: str = "Test User",
    is_active: bool = True,
) -> User:
    email = email or f"{role}-{id(object())}@example.com"
    user = User(
        email=email,
        hashed_password=hash_password(password),
        full_name=full_name,
        role=role,
        tenant_id=tenant.id if tenant else None,
        is_active=is_active,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def login(client: TestClient, email: str, password: str = DEFAULT_PASSWORD):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return response
