import time

import httpx
import pyotp
import pytest
import pytest_asyncio

from app.db.session import get_db
from app.main import app
from app.models.user import AccountAuthenticator, AccountRecoveryCode, AccountSession, User

AUTH = "/api/v1/auth"
ME = "/api/v1/users/me"
SECURITY = ME + "/security"


@pytest_asyncio.fixture
async def api(db):
    def get_test_db():
        yield db

    app.dependency_overrides[get_db] = get_test_db
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


async def login(api, account, code=None):
    return await api.post(AUTH + "/login/access-token",
                       data={"username": account["username"], "password": account["password"]},
                       headers={"X-MFA-Code": code} if code else {})


def bearer(response):
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


@pytest.mark.asyncio
async def test_one_session_can_be_revoked_without_revoking_another(api, normal_user, admin_user):
    first = bearer(await login(api, normal_user))
    second = bearer(await login(api, normal_user))
    listing = (await api.get(SECURITY, headers=first)).json()["sessions"]
    assert len(listing) == 2
    other = next(item["id"] for item in listing if not item["current"])
    assert (await api.delete(SECURITY + "/sessions/" + other, headers=admin_user["headers"])).status_code == 404
    assert (await api.delete(SECURITY + "/sessions/" + other, headers=first)).json() == {"signed_out": False}
    assert (await api.get(ME, headers=second)).status_code == 401
    assert (await api.post(AUTH + "/refresh", headers=second)).status_code == 401
    assert (await api.get(ME, headers=first)).status_code == 200
    assert (await api.post(AUTH + "/logout/all", headers=first)).status_code == 200
    assert (await api.get(ME, headers=first)).status_code == 401


@pytest.mark.asyncio
async def test_authenticator_and_recovery_code_are_single_use(api, db, normal_user):
    headers = bearer(await login(api, normal_user))
    start = await api.post(SECURITY + "/authenticator/options", headers=headers,
                           json={"password": normal_user["password"]})
    setup = start.json()
    totp = pyotp.TOTP(setup["secret"])
    now = int(time.time())
    first = totp.at(now)
    response = await api.post(SECURITY + "/authenticator/confirm", headers=headers,
                           json={"challenge_id": setup["challenge_id"], "code": first})
    assert response.status_code == 200
    codes = response.json()["codes"]
    assert len(codes) == 8
    assert db.get(AccountAuthenticator, normal_user["user"].id).encrypted_secret != setup["secret"]
    assert all(row.digest not in codes for row in db.query(AccountRecoveryCode).all())
    assert (await login(api, normal_user)).json()["detail"] == "MFA_REQUIRED_TOTP"
    assert (await login(api, normal_user, first)).status_code == 400
    assert (await login(api, normal_user, codes[0])).status_code == 200
    assert (await login(api, normal_user, codes[0])).status_code == 400
    second = totp.at(now + 30)
    assert (await login(api, normal_user, second)).status_code == 200
    assert (await login(api, normal_user, second)).status_code == 400


@pytest.mark.asyncio
async def test_hidden_profile_has_no_public_identity_and_account_can_be_exported_and_deleted(api, db, normal_user, admin_user):
    headers = bearer(await login(api, normal_user))
    identity = normal_user["user"].id
    owner = "/api/v1/users/profiles/" + normal_user["username"]
    response = await api.put(SECURITY + "/privacy", headers=headers, json={
        "profile_visible": False, "use_alias": True, "alias": "Field Operator",
    })
    assert response.status_code == 200
    assert (await api.get(owner, headers=admin_user["headers"])).status_code == 404
    rank = (await api.get("/api/v1/users/leaderboard", headers=admin_user["headers"])).json()["top"]
    row = next(player for player in rank if player["is_alias"])
    assert row["username"] == "Field Operator" and not row["has_avatar"]
    confirmation = {"password": normal_user["password"]}
    response = await api.post(SECURITY + "/export", headers=headers, json=confirmation)
    assert response.status_code == 200
    assert response.json()["profile"]["username"] == normal_user["username"]
    assert "hashed_password" not in response.text
    assert (await api.post(SECURITY + "/delete", headers=headers, json=confirmation)).status_code == 200
    assert (await api.get(ME, headers=headers)).status_code == 401
    assert db.get(User, identity) is None
    assert not db.query(AccountSession).filter_by(user_id=identity).count()


def test_profile_visibility_migration_preserves_existing_rows(tmp_path):
    from sqlalchemy import create_engine, text
    from app.db.migrations import run_db_migrations

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)"))
        db.execute(text("INSERT INTO users VALUES (1, 'existing_user')"))

    run_db_migrations(engine)
    run_db_migrations(engine)
    with engine.connect() as db:
        row = db.execute(text(
            "SELECT username, public_profile_visible, public_avatar_visible, public_bio_visible, "
            "public_links_visible, leaderboard_alias FROM users"
        )).one()
        assert tuple(row) == ("existing_user", 1, 1, 1, 1, None)
    engine.dispose()


def test_notification_recipient_migration(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.db.migrations import run_db_migrations

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as db:
        db.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        db.execute(text("CREATE TABLE account_notifications (id INTEGER PRIMARY KEY)"))

    run_db_migrations(engine)
    run_db_migrations(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("account_notifications")}
    assert columns == {"id", "recipient"}
    engine.dispose()


@pytest.mark.asyncio
async def test_passkey_login_options_require_the_configured_origin(api):
    # Served from another address, the page passes the same-origin check but not the passkey one.
    response = await api.post(AUTH + "/passkey/options",
                              headers={"Origin": "https://elsewhere.invalid", "Host": "elsewhere.invalid"})
    assert response.status_code == 400
    assert response.json()["detail"] == "PASSKEY_UNAVAILABLE"


@pytest.mark.asyncio
async def test_recovery_login_remains_available_during_email_outage(api, db, normal_user, monkeypatch):
    from app.services.account_security import replace_recovery_codes

    user = normal_user["user"]
    user.is_mfa_enabled = True
    codes = replace_recovery_codes(db, user)
    db.commit()
    monkeypatch.setattr("app.core.email.send_email_otp", lambda email, code: False)
    assert (await login(api, normal_user)).json()["detail"] == "MFA_REQUIRED_EMAIL_UNAVAILABLE"
    assert (await login(api, normal_user, codes[0])).status_code == 200
