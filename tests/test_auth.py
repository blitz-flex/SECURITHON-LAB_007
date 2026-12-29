from datetime import timedelta

import pytest
from fastapi import status
from sqlalchemy import select

from app.db.session import utc_now
from app.models.user import AccountSession
from app.services.platform_config import PLATFORM_CONFIG

def test_register_new_user_success(client):
    payload = {
        "username": "newuser",
        "email": "newuser@example.com",
        "password": "securepassword123"
    }
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["username"] == payload["username"]
    assert data["email"] == payload["email"]
    assert "password" not in data

def test_register_duplicate_username_fails(client, normal_user):
    payload = {
        "username": normal_user["username"], # Taken
        "email": "different_email@example.com",
        "password": "anotherpassword1"
    }
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "already exists" in response.json()["detail"]

def test_register_invalid_email_fails(client):
    payload = {
        "username": "someuser",
        "email": "not-an-email", # Invalid email format
        "password": "somepassword123"
    }
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

def test_login_success(client, normal_user):
    # Form data login
    login_data = {
        "username": normal_user["username"],
        "password": normal_user["password"]
    }
    response = client.post("/api/v1/auth/login/access-token", data=login_data)
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"

def test_login_incorrect_password(client, normal_user):
    login_data = {
        "username": normal_user["username"],
        "password": "WrongPasswordHere"
    }
    response = client.post("/api/v1/auth/login/access-token", data=login_data)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Incorrect username or password" in response.json()["detail"]

def test_login_non_existent_user(client):
    login_data = {
        "username": "doesnotexist",
        "password": "somepassword"
    }
    response = client.post("/api/v1/auth/login/access-token", data=login_data)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Incorrect username or password" in response.json()["detail"]


def test_logout_revokes_refresh_token_and_cookie(client, normal_user):
    headers = normal_user["headers"]
    response = client.post("/api/v1/auth/refresh", headers=headers)
    assert response.status_code == 200
    assert response.cookies["access_token"] == response.json()["access_token"]
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200
    assert "access_token" not in client.cookies
    assert client.get("/api/v1/users/me", headers=headers).status_code == 401


def test_login_never_reactivates_disabled_admin(client, admin_user, db):
    user = admin_user["user"]
    user.is_active = False
    db.commit()
    response = client.post("/api/v1/auth/login/access-token", data={
        "username": user.username, "password": admin_user["password"],
    })
    assert response.status_code == 400 and not user.is_active


def _sign_in(client, username, password):
    return client.post("/api/v1/auth/login/access-token", data={"username": username, "password": password})


@pytest.mark.parametrize("username", ["testuser", "nobody"])
def test_password_guessing_is_throttled(client, normal_user, username):
    for _ in range(5):
        assert _sign_in(client, username, "wrong-password").status_code == 400
    blocked = _sign_in(client, username, "password123")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "SECURITY_RATE_LIMIT"


def test_successful_sign_in_clears_failed_attempts(client, normal_user):
    name = normal_user["user"].username
    for _ in range(2):
        for _ in range(4):
            assert _sign_in(client, name, "wrong-password").status_code == 400
        assert _sign_in(client, name, "password123").status_code == 200


@pytest.mark.parametrize("account, limit", [("admin_user", 30), ("normal_user", None)])
def test_only_idle_administrators_are_signed_out(client, db, request, monkeypatch, account, limit):
    account = request.getfixturevalue(account)
    token = _sign_in(client, account["username"], account["password"]).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/users/me", headers=headers).json()["idle_timeout_minutes"] == limit

    def leave_idle(minutes):
        session = db.scalar(select(AccountSession).where(AccountSession.user_id == account["user"].id))
        session.last_active = utc_now() - timedelta(minutes=minutes)
        db.commit()

    leave_idle(29)
    assert client.get("/api/v1/users/me", headers=headers).status_code == 200
    # A longer setting applies to sessions that are already open.
    monkeypatch.setitem(PLATFORM_CONFIG, "session_timeout", 60)
    leave_idle(45)
    assert client.get("/api/v1/users/me", headers=headers).status_code == 200
    monkeypatch.setitem(PLATFORM_CONFIG, "session_timeout", 30)
    leave_idle(45)
    expected = 401 if limit else 200
    assert client.get("/api/v1/users/me", headers=headers).status_code == expected
    assert client.post("/api/v1/auth/refresh", headers=headers).status_code == expected
