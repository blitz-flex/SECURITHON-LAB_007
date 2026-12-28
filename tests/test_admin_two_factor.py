"""When the platform asks administrators for a second factor, a password alone must open nothing."""
import pyotp
import pytest

from app.models.user import AccountAuthenticator
from app.services.platform_config import PLATFORM_CONFIG
from app.services.account_security import encrypt_authenticator

ADMIN_CALLS = [
    ("GET", "/api/v1/admin/users", None),
    ("GET", "/api/v1/admin/settings", None),
    ("POST", "/api/v1/admin/system/backup", None),
    ("POST", "/api/v1/system/shell", {"command": "status"}),
    ("GET", "/api/v1/support?staff=true", None),
    ("GET", "/api/v1/support/pending-count", None),
]


@pytest.fixture
def enforced(monkeypatch):
    monkeypatch.setitem(PLATFORM_CONFIG, "enforce_2fa", True)


def add_authenticator(db, user):
    db.add(AccountAuthenticator(user_id=user.id, encrypted_secret=encrypt_authenticator(pyotp.random_base32()), last_counter=0))
    db.commit()


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_password_only_administrator_is_refused(client, admin_user, enforced, method, path, body):
    response = client.request(method, path, headers=admin_user["headers"], json=body)
    assert response.status_code == 403
    assert response.json()["detail"] == "ADMIN_2FA_REQUIRED"


@pytest.mark.parametrize("factor", ["email", "totp"])
def test_second_factor_opens_the_admin_area(client, db, admin_user, enforced, factor):
    if factor == "email":
        admin_user["user"].is_mfa_enabled = True
        db.commit()
    else:
        add_authenticator(db, admin_user["user"])
    for method, path, body in ADMIN_CALLS:
        if not path.endswith("/backup"):
            assert client.request(method, path, headers=admin_user["headers"], json=body).status_code == 200, path
    assert client.get("/admin/overview", headers=admin_user["headers"]).status_code == 200


@pytest.mark.parametrize("language,text", [("en", "Administrators must use"), ("ka", "ადმინისტრატორებისთვის")])
def test_admin_pages_lead_to_the_security_settings(client, admin_user, enforced, language, text):
    response = client.get("/admin/overview", headers=admin_user["headers"], follow_redirects=False)
    assert response.status_code == 303
    client.cookies.set("language", language)
    notice = f'role="alert">{text}'
    assert notice in client.get(response.headers["location"]).text
    assert notice not in client.get("/settings/security").text


def test_students_are_refused_as_before(client, normal_user, enforced):
    for method, path, body in ADMIN_CALLS:
        response = client.request(method, path, headers=normal_user["headers"], json=body)
        assert (response.status_code, response.json()["detail"]) == (403, "Admin access required.")
    assert client.get("/admin/overview", headers=normal_user["headers"]).status_code == 403


def test_administrators_cannot_lock_themselves_out(client, db, admin_user, monkeypatch):
    monkeypatch.setitem(PLATFORM_CONFIG, "enforce_2fa", False)
    url, headers = "/api/v1/admin/settings", admin_user["headers"]
    refused = client.post(url, headers=headers, json={"enforce_2fa": True, "max_login_attempts": 7})
    assert (refused.status_code, refused.json()["detail"]) == (409, "ADMIN_2FA_SETUP_FIRST")
    assert PLATFORM_CONFIG["enforce_2fa"] is False and PLATFORM_CONFIG["max_login_attempts"] != 7
    add_authenticator(db, admin_user["user"])
    assert client.post(url, headers=headers, json={"enforce_2fa": True}).status_code == 200
    assert client.get(url, headers=headers).json()["enforce_2fa"] is True


def test_nothing_changes_while_the_option_is_off(client, admin_user, monkeypatch):
    monkeypatch.setitem(PLATFORM_CONFIG, "enforce_2fa", False)
    assert client.get("/admin/overview", headers=admin_user["headers"]).status_code == 200
    assert client.get("/api/v1/admin/settings", headers=admin_user["headers"]).status_code == 200
