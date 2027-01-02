import os
import pytest
from fastapi.testclient import TestClient

import secrets
import tempfile

_test_dir = tempfile.TemporaryDirectory(prefix="securithon-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_test_dir.name}/test.db"
os.environ["SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["DOCKER_HOST"] = f"unix://{_test_dir.name}/disabled.sock"
# A developer's own mail account must never be used by a test.
os.environ["SMTP_USER"] = os.environ["SMTP_PASSWORD"] = ""
# Nor their Google client; a test that needs one sets a made-up client itself.
os.environ["GOOGLE_CLIENT_ID"] = os.environ["GOOGLE_CLIENT_SECRET"] = os.environ["GOOGLE_REDIRECT_URI"] = ""

# Import after setting the env var so that the engine loads the test database
from app.main import app
from app.db.session import Base, engine, get_db
from app.crud import user as user_crud
from app.schemas.user import UserCreate
from app.core.security import create_access_token
from app.core import sandbox

sandbox.LOCK_DIR = _test_dir.name  # lock files made by tests are removed with the rest

@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    # Clean tables using metadata instead of deleting file to avoid breaking open engine descriptors
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    
    yield
    
    engine.dispose()
    _test_dir.cleanup()

@pytest.fixture(scope="function")
def db():
    # Provide a function-scoped database session, and rollback any changes to keep tests isolated
    connection = engine.connect()
    transaction = connection.begin()
    from sqlalchemy.orm import sessionmaker
    Session = sessionmaker(bind=connection)
    session = Session()
    
    yield session
    
    session.close()
    transaction.rollback()
    connection.close()

@pytest.fixture(scope="function")
def client(db):
    # Share the test transaction across request dependencies.
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def normal_user(db):
    """Creates a normal user and returns their token and user object."""
    username = "testuser"
    email = "testuser@example.com"
    password = "password123"
    
    # Check if user already exists in this transaction
    existing = user_crud.get_by_username(db, username=username)
    if existing:
        user_crud.delete(db, id=existing.id) # if delete exists, or just roll back / ignore
        
    user_in = UserCreate(
        username=username,
        email=email,
        password=password,
        is_superuser=False
    )
    db_user = user_crud.create(db, obj_in=user_in)
    db_user.is_pro = True  # every lab is open to this account; tests of the free plan take it away
    db.commit()
    token = create_access_token(subject=username)
    return {
        "user": db_user,
        "username": username,
        "email": email,
        "password": password,
        "token": token,
        "headers": {"Authorization": f"Bearer {token}"}
    }

@pytest.fixture(scope="function")
def admin_user(db):
    """Creates an admin user and returns their token and user object."""
    username = "admin"
    email = "admin@example.com"
    password = "adminpassword1"
    
    user_in = UserCreate(
        username=username,
        email=email,
        password=password,
        is_superuser=True
    )
    db_user = user_crud.create(db, obj_in=user_in)
    # Ensure they are superuser
    db_user.is_superuser = True
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    
    token = create_access_token(subject=username)
    return {
        "user": db_user,
        "username": username,
        "email": email,
        "password": password,
        "token": token,
        "headers": {"Authorization": f"Bearer {token}"}
    }


@pytest.fixture(scope="function", autouse=True)
def reset_cisa_cache():
    from app.api.v1.endpoints.infrasec import clear_cisa_kev_cache
    clear_cisa_kev_cache()
    yield
    clear_cisa_kev_cache()

@pytest.fixture
def live_sql():
    from app.api.v1.endpoints import infrasec
    infrasec._cisa_kev_cache["items"] = [{
        "cveID": "CVE-2026-9901", "dateAdded": "2026-01-20",
        "vulnerabilityName": "SQL Injection", "_lab_difficulty": "Easy",
    }]
    return "LIVE_REAL_CVE-2026-9901"


@pytest.fixture(autouse=True)
def offline_intel(monkeypatch):
    from app.api.v1.endpoints import appsec, appsec_intel

    async def offline(*args, **kwargs):
        return []

    for module in (appsec, appsec_intel):
        for name in ("fetch_github_advisory", "fetch_artifact_hub_policies", "fetch_nvd_cwe_intel"):
            monkeypatch.setattr(module, name, offline)
