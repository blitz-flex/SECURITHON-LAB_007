import re

import pytest
from fastapi import status
from app.core.config import settings
from app.crud import user as user_crud
from app.db.session import utc_now
from app.schemas.user import UserCreate
from app.services.notifications import deliver_email, enqueue
from app.web.i18n import CATALOGS

def test_get_profile_authenticated(client, normal_user):
    response = client.get("/api/v1/users/me", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["username"] == normal_user["username"]
    assert data["email"] == normal_user["email"]

def test_get_profile_unauthenticated(client):
    response = client.get("/api/v1/users/me")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED

def test_update_profile_success(client, normal_user):
    payload = {
        "full_name": "New Full Name",
        "password": "NewSecurePassword1",
        "current_password": "password123"
    }
    response = client.put("/api/v1/users/me", json=payload, headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["full_name"] == "New Full Name"

@pytest.fixture
def outbox(monkeypatch):
    codes = []
    monkeypatch.setattr("app.core.email.send_email_otp", lambda email, code: not codes.append(code))
    return codes


def test_mfa_setup_flow(client, normal_user, outbox):
    response = client.post("/api/v1/users/me/mfa-setup", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "otp_sent"
    assert "Verification code sent to" in data["message"]

def test_mfa_verify_and_enable(client, normal_user, db, outbox):
    # Step 1: Init setup
    client.post("/api/v1/users/me/mfa-setup", headers=normal_user["headers"])
    db_user = user_crud.get_by_username(db, username=normal_user["username"])
    
    # Step 2: Get current OTP code
    code = outbox[0]
    assert code != db_user.sms_otp
    
    # Step 3: Verify and enable
    verify_payload = {"code": code}
    verify_response = client.post(
        "/api/v1/users/me/mfa-verify",
        json=verify_payload,
        headers=normal_user["headers"]
    )
    assert verify_response.status_code == status.HTTP_200_OK
    assert verify_response.json()["status"] == "success"
    
    # Step 4: Verify it's actually enabled in profile
    me_response = client.get("/api/v1/users/me", headers=normal_user["headers"])
    assert me_response.json()["is_mfa_enabled"] is True


def test_lab_progress_sync_does_not_trust_client_solved_ids(client, normal_user, db):
    sync = client.post(
        "/api/v1/users/me/lab-progress/sync",
        json={"solved_ids": ["cwe89", "FAKE_XP_1"]},
        headers=normal_user["headers"],
    )
    assert sync.status_code == 200
    data = sync.json()
    assert "security_node" in data
    assert "skills" in data
    assert data["labs_solved"] == 0
    assert data["points"] == (normal_user["user"].points or 0)
    assert "exploitation" in data["skills"]

    stats = client.get("/api/v1/users/me/tactical-stats", headers=normal_user["headers"])
    assert stats.status_code == 200
    assert stats.json()["labs_solved"] == 0

    db.expire_all()
    user_db = user_crud.get(db, normal_user["user"].id)
    assert "cwe89" not in user_crud.get_solved_labs(user_db)
    assert "FAKE_XP_1" not in user_crud.get_solved_labs(user_db)


def test_profile_does_not_repair_points_from_persisted_solved_labs(client, normal_user, db):
    user_crud.set_solved_labs(db, db_user=normal_user["user"], lab_ids=["cwe89"])
    user_crud.update_points(db, db_user=normal_user["user"], points=0)

    response = client.get("/api/v1/users/me", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["points"] == 0
    assert "cwe89" in data["solved_labs"]


def test_profile_repair_ignores_unknown_solved_lab_ids(client, normal_user, db):
    user_crud.set_solved_labs(db, db_user=normal_user["user"], lab_ids=["FAKE_XP_1"])
    user_crud.update_points(db, db_user=normal_user["user"], points=0)

    response = client.get("/api/v1/users/me", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["points"] == 0
    assert "FAKE_XP_1" in data["solved_labs"]


def test_leaderboard_uses_persisted_measured_metrics(client, normal_user, db):
    user_crud.record_leaderboard_metrics(
        db,
        db_user=normal_user["user"],
        efficiency_score=91,
        clean_code_score=87,
    )
    user_crud.update_points(db, db_user=normal_user["user"], points=250)

    response = client.get("/api/v1/users/leaderboard", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    me = response.json()["me"]
    assert me["efficiency"] == 91
    assert me["clean_code"] == 87
    assert me["total"] == 250


def test_leaderboard_delta_tracks_rank_movement(client, normal_user, db):
    rival = user_crud.create(
        db,
        obj_in=UserCreate(
            username="deltauser",
            email="deltauser@example.com",
            password="password123",
            is_superuser=False,
        ),
    )
    user_crud.update_points(db, db_user=normal_user["user"], points=100)
    user_crud.update_points(db, db_user=rival, points=200)

    first = client.get("/api/v1/users/leaderboard", headers=normal_user["headers"])
    assert first.status_code == status.HTTP_200_OK
    assert first.json()["me"]["rank"] == 2
    assert first.json()["me"]["delta"] == -1

    user_crud.update_points(db, db_user=normal_user["user"], points=300)
    second = client.get("/api/v1/users/leaderboard", headers=normal_user["headers"])

    assert second.status_code == status.HTTP_200_OK
    data = second.json()
    assert data["me"]["rank"] == 1
    assert data["me"]["delta"] == 1
    rival_row = next(row for row in data["top"] if row["username"] == "deltauser")
    assert rival_row["delta"] == -1

    refreshed = client.get("/api/v1/users/leaderboard", headers=normal_user["headers"])
    assert refreshed.status_code == status.HTTP_200_OK
    assert refreshed.json()["me"]["delta"] == 1


def test_points_endpoint_is_removed_fails(client, normal_user):
    # Calling the deleted endpoints should result in 404
    response_get = client.get("/api/v1/users/me/points", headers=normal_user["headers"])
    assert response_get.status_code == status.HTTP_404_NOT_FOUND
    
    response_put = client.put(
        "/api/v1/users/me/points",
        json={"points": 99999},
        headers=normal_user["headers"]
    )
    assert response_put.status_code == status.HTTP_404_NOT_FOUND


def test_otp_is_purpose_bound_and_single_use(db, normal_user, outbox):
    from app.core.email import issue_code, consume_code
    user = normal_user["user"]
    assert issue_code(db, user, "setup")
    assert not consume_code(db, user, "login", outbox[0])
    assert consume_code(db, user, "setup", outbox[0])
    db.commit()
    assert not consume_code(db, user, "setup", outbox[0])


def test_unavailable_mail_does_not_claim_success(client, normal_user, monkeypatch):
    monkeypatch.setattr("app.core.email.send_email_otp", lambda email, code: False)
    res = client.post("/api/v1/users/me/mfa-setup", headers=normal_user["headers"])
    assert res.status_code == 503
    assert not normal_user["user"].sms_otp


def test_large_catalog_first_solve_and_legacy_history(client, normal_user, db):
    from app.api.v1.endpoints import infrasec

    infrasec._cisa_kev_cache["items"] = [
        {"cveID": f"CVE-2026-{i + 5000}", "dateAdded": "2026-01-02"} for i in range(268)
    ]
    user_crud.set_solved_labs(db, db_user=normal_user["user"], lab_ids=["LIVE_REAL_100", "APPSEC_NVD_001"])
    headers = normal_user["headers"]
    stats = client.get("/api/v1/users/me/tactical-stats", headers=headers).json()
    me = client.get("/api/v1/users/leaderboard", headers=headers).json()["me"]
    assert stats["labs_solved"] == me["labs_solved"] == 1
    assert stats["labs_total"] == me["labs_total"] == 292
    assert stats["security_node"] == 1 and "1/292" in stats["security_node_label"]
    assert "LIVE_REAL_100" in user_crud.get_solved_labs(normal_user["user"])


def test_email_mfa_login_and_disable_require_confirmation(client, normal_user, outbox):
    headers = normal_user["headers"]
    profile = "/api/v1/users/me"
    assert client.post(profile + "/mfa-setup", headers=headers).status_code == 200
    assert client.post(profile + "/mfa-verify", headers=headers, json={"code": outbox[-1]}).status_code == 200
    login = "/api/v1/auth/login/access-token"
    credentials = {key: normal_user[key] for key in ("username", "password")}
    assert client.post(login, data=credentials).json()["detail"] == "MFA_REQUIRED"
    code = outbox[-1]
    assert client.post(login, data=credentials, headers={"X-MFA-Code": code}).status_code == 200
    assert client.post(login, data=credentials, headers={"X-MFA-Code": code}).status_code == 400
    assert client.put(profile + "/mfa-email", headers=headers, json={"enabled": False}).status_code == 400
    payload = {"enabled": False, "current_password": credentials["password"]}
    assert client.put(profile + "/mfa-email", headers=headers, json=payload).status_code == 400
    assert client.post(profile + "/security/email-code", headers=headers,
                       json={"password": credentials["password"]}).status_code == 200
    payload["security_code"] = outbox[-1]
    assert client.put(profile + "/mfa-email", headers=headers, json=payload).status_code == 200
    assert client.get(profile, headers=headers).json()["is_mfa_enabled"] is False


def test_password_reset_requires_correct_code_and_revokes_sessions(client, normal_user, outbox):
    url = "/api/v1/auth/password-reset/"
    account = {"account": normal_user["email"]}
    assert client.post(url + "request", json=account).status_code == 200
    payload = {**account, "code": outbox[0], "new_password": "UpdatedPassword123"}
    assert client.post(url + "confirm", json=payload).status_code == 200
    assert client.post(url + "confirm", json=payload).status_code == 400
    assert client.get("/api/v1/users/me", headers=normal_user["headers"]).status_code == 401


def test_email_mfa_setup_codes_are_limited(client, normal_user, outbox, monkeypatch):
    monkeypatch.setattr("app.services.account_security._rate_window", lambda: 1)
    headers = normal_user["headers"]
    profile = "/api/v1/users/me"
    for _ in range(3):
        assert client.post(profile + "/mfa-setup", headers=headers).status_code == 200
    refused = client.post(profile + "/mfa-setup", headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (429, "SECURITY_RATE_LIMIT")
    assert len(outbox) == 3

    wrong = "000000" if outbox[-1] != "000000" else "111111"
    for _ in range(8):
        assert client.post(profile + "/mfa-verify", headers=headers, json={"code": wrong}).status_code == 400
    # The right code is refused as well, so guessing cannot continue behind the limit.
    assert client.post(profile + "/mfa-verify", headers=headers, json={"code": outbox[-1]}).status_code == 429
    assert client.get(profile, headers=headers).json()["is_mfa_enabled"] is False


@pytest.fixture
def mailbox(monkeypatch):
    letters = []

    def send(to, subject, body):
        letters.append((to, body))
        return True

    monkeypatch.setattr("app.core.email.send_email", send)
    monkeypatch.setattr("app.services.notifications.send_email", send)
    monkeypatch.setattr("app.services.account_security._rate_window", lambda: 1)
    monkeypatch.setattr(settings, "SMTP_USER", "mailer@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-only")
    return letters


def _code(letter):
    return re.search(r"\d{6}", letter[1])[0]


def _ask_for_email(client, user, address, *, password=None, code="", headers=None):
    return client.post("/api/v1/users/me/security/email", headers=headers or user["headers"],
                       json={"email": address, "password": password or user["password"], "code": code})


def _confirm_email(client, user, address, code, *, headers=None):
    return client.post("/api/v1/users/me/security/email/confirm", headers=headers or user["headers"],
                       json={"email": address, "code": code})


def _email_of(client, user):
    return client.get("/api/v1/users/me", headers=user["headers"]).json()["email"]


def test_email_changes_only_with_the_code_sent_to_the_new_address(client, normal_user, mailbox):
    profile, headers = "/api/v1/users/me", normal_user["headers"]
    refused = client.put(profile, headers=headers, json={"email": "new@example.com",
                                                         "current_password": normal_user["password"]})
    assert (refused.status_code, refused.json()["detail"]) == (400, "EMAIL_CHANGE_NEEDS_CODE")
    # A page may still send the address the account already has, in any letter case.
    same = {"email": normal_user["email"].upper(), "full_name": "Kept"}
    assert client.put(profile, headers=headers, json=same).json()["email"] == normal_user["email"]

    wrong_password = _ask_for_email(client, normal_user, "new@example.com", password="not-the-password1")
    assert wrong_password.json()["detail"] == "INCORRECT_CURRENT_PASSWORD"
    assert not mailbox

    assert _ask_for_email(client, normal_user, "New@Example.com").status_code == 200
    [letter] = mailbox
    assert letter[0] == "new@example.com" and normal_user["username"] in letter[1]
    assert _email_of(client, normal_user) == normal_user["email"]

    code = _code(letter)
    wrong = "000000" if code != "000000" else "111111"
    assert _confirm_email(client, normal_user, "new@example.com", wrong).json()["detail"] == "INVALID_EMAIL_CODE"
    # The code belongs to the address it was mailed to.
    assert _confirm_email(client, normal_user, "other@example.com", code).status_code == 400
    done = _confirm_email(client, normal_user, "new@example.com", code)
    assert (done.status_code, done.json()["email"]) == (200, "new@example.com")
    assert _confirm_email(client, normal_user, "new@example.com", code).status_code == 400


def test_email_change_also_warns_the_replaced_address(client, normal_user, db, mailbox):
    def change_email(address):
        assert _ask_for_email(client, normal_user, address).status_code == 200
        assert _confirm_email(client, normal_user, address, _code(mailbox[-1])).status_code == 200
        mailbox.clear()

    change_email("second@example.com")
    deliver_email(db, utc_now())
    assert sorted(to for to, _ in mailbox) == ["second@example.com", normal_user["email"]]
    warning = next(body for to, body in mailbox if to == normal_user["email"])
    assert normal_user["username"] in warning

    change_email("third@example.com")
    # Whoever took the account over cannot call the warning back by switching security e-mails off.
    preferences = "/api/v1/users/me/notifications"
    silenced = {**client.get(preferences, headers=normal_user["headers"]).json(), "email_security": False}
    assert client.patch(preferences, headers=normal_user["headers"], json=silenced).status_code == 200
    deliver_email(db, utc_now())
    assert [to for to, _ in mailbox] == ["second@example.com"]


def test_email_change_letters_and_guesses_are_limited(client, normal_user, admin_user, mailbox):
    for _ in range(3):
        assert _ask_for_email(client, normal_user, "wanted@example.com").status_code == 200
    assert _ask_for_email(client, normal_user, "another@example.com").status_code == 429
    # One mailbox cannot be flooded from a second account either.
    assert _ask_for_email(client, admin_user, "wanted@example.com").status_code == 429
    assert len(mailbox) == 3

    code = _code(mailbox[-1])
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(8):
        assert _confirm_email(client, normal_user, "wanted@example.com", wrong).status_code == 400
    assert _confirm_email(client, normal_user, "wanted@example.com", code).status_code == 429
    assert _email_of(client, normal_user) == normal_user["email"]


def test_email_change_is_refused_for_a_taken_address_or_without_mail(client, normal_user, admin_user, db,
                                                                     mailbox, monkeypatch):
    taken = _ask_for_email(client, normal_user, admin_user["email"].upper())
    assert taken.json()["detail"] == "EMAIL_ALREADY_REGISTERED"

    assert _ask_for_email(client, normal_user, "late@example.com").status_code == 200
    admin_user["user"].email = "late@example.com"
    db.commit()
    late = _confirm_email(client, normal_user, "late@example.com", _code(mailbox[-1]))
    assert late.json()["detail"] == "EMAIL_ALREADY_REGISTERED"

    monkeypatch.setattr("app.core.email.send_email", lambda *letter: False)
    unsent = _ask_for_email(client, normal_user, "free@example.com")
    assert (unsent.status_code, unsent.json()["detail"]) == (503, "SECURITY_EMAIL_UNAVAILABLE")
    assert _email_of(client, normal_user) == normal_user["email"]


def test_changing_the_password_cancels_a_pending_email_change(client, normal_user, mailbox):
    assert _ask_for_email(client, normal_user, "new@example.com").status_code == 200
    code = _code(mailbox[-1])
    assert client.put("/api/v1/users/me", headers=normal_user["headers"], json={
        "password": "ReplacedPassword1", "current_password": normal_user["password"],
    }).status_code == 200
    token = client.post("/api/v1/auth/login/access-token", data={
        "username": normal_user["username"], "password": "ReplacedPassword1",
    }).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert _confirm_email(client, normal_user, "new@example.com", code, headers=headers).status_code == 400


def test_email_change_asks_for_the_second_factor(client, normal_user, mailbox):
    headers, profile = normal_user["headers"], "/api/v1/users/me"
    assert client.post(profile + "/mfa-setup", headers=headers).status_code == 200
    assert client.post(profile + "/mfa-verify", headers=headers, json={"code": _code(mailbox[-1])}).status_code == 200

    refused = _ask_for_email(client, normal_user, "new@example.com")
    assert refused.json()["detail"] == "SECURITY_EMAIL_CODE_REQUIRED"
    assert client.post(profile + "/security/email-code", headers=headers,
                       json={"password": normal_user["password"]}).status_code == 200
    assert mailbox[-1][0] == normal_user["email"]
    assert _ask_for_email(client, normal_user, "new@example.com", code=_code(mailbox[-1])).status_code == 200
    assert mailbox[-1][0] == "new@example.com"
    assert _confirm_email(client, normal_user, "new@example.com", _code(mailbox[-1])).status_code == 200


def test_the_newest_notice_is_shown_and_closing_it_clears_the_older_ones(client, db, normal_user, admin_user):
    def happen(action):
        user_crud.record_security_event(db, normal_user["user"], action)
        db.commit()

    def waiting(who):
        return client.get("/api/v1/users/me/notices", headers=who["headers"]).json()

    def close(notice):
        address = f"/api/v1/users/me/notices/{notice['id']}/read"
        assert client.post(address, headers=normal_user["headers"]).status_code == 204

    events = CATALOGS["en"]["client"]["security_activity_events"]
    happen("google_linked")
    enqueue(db, admin_user["user"], "maintenance")
    happen("google_unlinked")

    [shown] = waiting(normal_user)
    assert events["google_unlinked"] in shown["message"]
    # One that arrives while this is still on screen is not closed unseen.
    happen("password_changed")
    close(shown)
    [later] = waiting(normal_user)
    assert events["password_changed"] in later["message"]
    close(later)

    assert waiting(normal_user) == []
    assert len(waiting(admin_user)) == 1
