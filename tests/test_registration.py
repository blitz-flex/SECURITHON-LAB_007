"""Registration with mail delivery configured: the address is confirmed before the account exists."""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.crud import user as user_crud
from app.db.session import utc_now
from app.main import app
from app.models.user import AccountSecurityChallenge
from app.services.platform_config import PLATFORM_CONFIG

REGISTER = "/api/v1/auth/register"
ACCOUNT = {"username": "newcomer", "email": "Newcomer@Example.com", "password": "password123",
           "full_name": "New Comer"}
TAKEN = "User with this username or email already exists."


@pytest.fixture(autouse=True)
def restore_config():
    original = dict(PLATFORM_CONFIG)
    yield
    PLATFORM_CONFIG.update(original)


@pytest.fixture
def mailbox(monkeypatch):
    letters = []
    monkeypatch.setattr("app.core.email.send_email", lambda *letter: not letters.append(letter))
    monkeypatch.setattr("app.services.account_security._rate_window", lambda: 1)
    monkeypatch.setattr(settings, "SMTP_USER", "mailer@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-only")
    return letters


def _start(client, **changes):
    response = client.post(REGISTER, json={**ACCOUNT, **changes})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "code_sent"
    return response.json()["registration_id"]


def _confirm(client, identifier, code):
    return client.post(REGISTER + "/confirm", json={"registration_id": identifier, "code": code})


def _code(letter):
    return re.search(r"\d{6}", letter[2])[0]


def _wrong(code):
    return "000000" if code != "000000" else "111111"


def test_without_mail_delivery_the_account_exists_at_once(client, db):
    assert client.post(REGISTER, json=ACCOUNT).status_code == 200
    assert user_crud.get_by_username(db, "newcomer").email == "newcomer@example.com"


def test_account_is_made_only_after_the_mailed_code(client, db, mailbox):
    identifier = _start(client)
    [letter] = mailbox
    assert letter[0] == "newcomer@example.com" and "newcomer" in letter[2]
    assert user_crud.get_by_username(db, "newcomer") is None

    code = _code(letter)
    assert _confirm(client, identifier, _wrong(code)).json()["detail"] == "INVALID_EMAIL_CODE"
    assert user_crud.get_by_username(db, "newcomer") is None
    made = _confirm(client, identifier, code)
    assert made.status_code == 200
    assert (made.json()["email"], made.json()["full_name"]) == ("newcomer@example.com", "New Comer")
    signed_in = client.post("/api/v1/auth/login/access-token",
                            data={"username": "newcomer", "password": ACCOUNT["password"]})
    assert signed_in.status_code == 200
    assert _confirm(client, identifier, code).json()["detail"] == "SECURITY_CHALLENGE_EXPIRED"


def test_unconfirmed_request_reserves_neither_name_nor_address(client, mailbox):
    first = _start(client)
    same_name = _start(client, email="other@example.com")
    same_address = _start(client, username="another")
    codes = [_code(letter) for letter in mailbox]

    assert _confirm(client, same_name, codes[1]).status_code == 200  # whoever confirms first gets the name
    assert _confirm(client, first, codes[0]).json()["detail"] == TAKEN
    assert _confirm(client, same_address, codes[2]).status_code == 200


def test_taken_name_or_address_gets_no_letter(client, db, normal_user, mailbox):
    normal_user["user"].email = "Mixed.Case@Example.com"  # an address saved before they were lower-cased
    db.commit()
    for change in ({"username": normal_user["username"]}, {"email": "mixed.case@example.com"}):
        assert client.post(REGISTER, json={**ACCOUNT, **change}).json()["detail"] == TAKEN
    assert not mailbox


def test_letter_is_in_the_language_of_the_page(client, mailbox):
    client.cookies.set("language", "ka")
    _start(client)
    assert "დადასტურების კოდია" in mailbox[0][2]


def test_code_expires(client, db, mailbox):
    identifier = _start(client)
    db.get(AccountSecurityChallenge, identifier).expires_at = utc_now()
    db.commit()
    assert _confirm(client, identifier, _code(mailbox[0])).json()["detail"] == "SECURITY_CHALLENGE_EXPIRED"


def test_guesses_are_limited(client, db, mailbox):
    identifier = _start(client)
    code = _code(mailbox[0])
    for _ in range(5):
        assert _confirm(client, identifier, _wrong(code)).status_code == 400
    assert _confirm(client, identifier, code).status_code == 429
    assert user_crud.get_by_username(db, "newcomer") is None


def test_letters_are_limited_per_address_and_per_client(client, mailbox, monkeypatch):
    monkeypatch.setattr("app.services.registration.LETTERS_PER_CLIENT", 5)

    def register(username, email=ACCOUNT["email"]):
        return client.post(REGISTER, json={**ACCOUNT, "username": username, "email": email}).status_code

    assert [register(f"user{number}") for number in range(4)] == [202, 202, 202, 429]
    assert register("fifth", "fifth@example.com") == 202
    assert register("sixth", "sixth@example.com") == 429
    assert len(mailbox) == 4


def test_closing_registration_stops_pending_requests(client, db, mailbox):
    identifier = _start(client)
    PLATFORM_CONFIG["allow_registration"] = False
    assert _confirm(client, identifier, _code(mailbox[0])).json()["detail"] == "REGISTRATION_DISABLED"
    assert client.post(REGISTER, json=ACCOUNT).status_code == 403
    assert user_crud.get_by_username(db, "newcomer") is None


def test_failed_delivery_stores_nothing(client, db, mailbox, monkeypatch):
    monkeypatch.setattr("app.core.email.send_email", lambda *letter: False)
    response = client.post(REGISTER, json=ACCOUNT)
    assert (response.status_code, response.json()["detail"]) == (503, "SECURITY_EMAIL_UNAVAILABLE")
    assert not db.scalars(select(AccountSecurityChallenge)).all()


def test_startup_warns_when_addresses_cannot_be_confirmed(caplog, monkeypatch):
    warning = "SMTP is not configured"
    with TestClient(app):
        assert warning in caplog.text
    monkeypatch.setattr(settings, "SMTP_USER", "mailer@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-only")
    caplog.clear()
    with TestClient(app):
        assert warning not in caplog.text
