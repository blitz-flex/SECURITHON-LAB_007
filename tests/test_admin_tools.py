"""What administrators can do beyond the list of accounts: refused sign-ins, attempts, messages and copies of the database."""
import shutil
import sqlite3
import stat
from datetime import timedelta

import pyotp
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.session import Base, utc_now
from app.models.audit import AuditLog
from app.models.platform import PlatformSetting
from app.models.user import (
    AccountAuthenticator, AccountNotification, AccountSession, ChallengeAttempt, FailedSignIn, SupportTicket, User,
)
from app.services import backups, notifications, sign_in_log
from app.services.account_security import encrypt_authenticator
from app.services.platform_config import PLATFORM_CONFIG

ADMIN = "/api/v1/admin"
COPY = "SEC_LAB_SNAP_20260101_101500.db"
NEW_ADDRESSES = [
    ("GET", "/failed-sign-ins", None), ("GET", "/attempts?user_id=1", None), ("GET", "/attempts/1/code", None),
    ("GET", "/users/1", None), ("PUT", "/mentor-limit", {"user_ids": [1], "limit": 5}),
    ("POST", "/messages", {"user_ids": [1], "subject": "a", "body": "b"}),
    ("GET", "/system/backups", None), ("GET", f"/system/backups/{COPY}", None),
    *(("POST", f"/system/backups/{COPY}/{step}", {"password": "x"}) for step in ("download", "restore", "delete")),
]


@pytest.fixture(autouse=True)
def journal(db, monkeypatch):
    """The audit log, written in the transaction of the test: another connection would wait for it in vain."""
    from app.api.v1.endpoints.admin import shared

    monkeypatch.setattr(shared, "SessionLocal", lambda: Session(db.get_bind()))
    return lambda: [(entry.action, entry.detail) for entry in db.scalars(select(AuditLog).order_by(AuditLog.id))]


@pytest.mark.parametrize("method,path,body", NEW_ADDRESSES)
def test_only_administrators_get_in(client, normal_user, admin_user, method, path, body, monkeypatch):
    assert client.request(method, ADMIN + path, json=body).status_code == 401
    assert client.request(method, ADMIN + path, json=body, headers=normal_user["headers"]).status_code == 403
    monkeypatch.setitem(PLATFORM_CONFIG, "enforce_2fa", True)
    refused = client.request(method, ADMIN + path, json=body, headers=admin_user["headers"])
    assert (refused.status_code, refused.json()["detail"]) == (403, "ADMIN_2FA_REQUIRED")


# ── Refused sign-ins ────────────────────────────────────────────────────────

def sign_in(client, name, password, **headers):
    client.cookies.clear()
    return client.post("/api/v1/auth/login/access-token", data={"username": name, "password": password}, headers=headers)


def refusals(client, admin_user):
    client.cookies.clear()
    return client.get(f"{ADMIN}/failed-sign-ins", headers=admin_user["headers"]).json()


def test_refused_sign_ins_are_shown_without_what_was_typed(client, db, normal_user, admin_user):
    assert sign_in(client, normal_user["username"], "wrong", **{"User-Agent": "Firefox/146.0"}).status_code == 400
    assert sign_in(client, "my-secret-password", "wrong").status_code == 400
    db.add(AccountAuthenticator(user_id=normal_user["user"].id, last_counter=0,
                                encrypted_secret=encrypt_authenticator(pyotp.random_base32())))
    db.commit()
    assert sign_in(client, normal_user["username"], normal_user["password"]).json()["detail"] == "MFA_REQUIRED_TOTP"
    assert sign_in(client, normal_user["username"], normal_user["password"], **{"X-MFA-Code": "abc"}).status_code == 400
    normal_user["user"].is_active = False
    db.commit()
    assert sign_in(client, normal_user["username"], normal_user["password"]).json()["detail"] == "Inactive user"

    answer = refusals(client, admin_user)
    assert [(entry["user"], entry["reason"]) for entry in answer["entries"]] == [
        ("testuser", "blocked"), ("testuser", "second_factor"), (None, "unknown"), ("testuser", "password")]
    assert "my-secret-password" not in str(answer)
    assert answer["entries"][-1]["user_agent"] == "Firefox/146.0" and answer["entries"][-1]["time"].endswith("Z")
    assert answer["last_day"] == 4 and answer["guessing"] == []
    person = client.get(f"{ADMIN}/users/{normal_user['user'].id}", headers=admin_user["headers"]).json()
    assert person["failed_sign_ins"] == 3 and person["registered_at"].endswith("Z")


def test_a_sign_in_that_succeeds_leaves_no_refusal(client, normal_user, admin_user):
    assert sign_in(client, normal_user["username"], normal_user["password"]).status_code == 200
    assert refusals(client, admin_user)["entries"] == []


def test_guessing_is_told_apart_from_a_forgotten_password(client, db, normal_user, admin_user):
    person, boss = normal_user["user"].id, admin_user["user"].id

    def refuse(times, address, user_id=None, ago=timedelta(0)):
        db.add_all(FailedSignIn(user_id=user_id, reason="password", address=address, user_agent="",
                                occurred_at=utc_now() - ago) for _ in range(times))

    refuse(4, "192.0.2.1", person)                          # somebody forgot it
    refuse(5, "192.0.2.2")                                  # one address tries many names
    refuse(9, "192.0.2.3", ago=timedelta(days=2))           # over by now
    for last in range(5):                                   # many addresses try one account
        refuse(1, f"198.51.100.{last}", boss)
    db.commit()
    found = refusals(client, admin_user)["guessing"]
    assert {(item["address"], item["user"], item["count"]) for item in found} == {("192.0.2.2", None, 5), (None, "admin", 5)}


def test_old_refusals_are_forgotten_and_cannot_fill_the_disk(db, normal_user, monkeypatch):
    db.add(FailedSignIn(user_id=None, reason="unknown", address="a", user_agent="",
                        occurred_at=utc_now() - sign_in_log.RETENTION - timedelta(minutes=1)))
    for _ in range(4):
        sign_in_log.record(db, normal_user["user"], "password", address="b" * 99, agent="c" * 999)
    monkeypatch.setattr(sign_in_log, "MAX_ROWS", 3)
    sign_in_log.purge(db)
    assert sign_in_log.count(db) == 3
    assert {len(entry.address) for entry, _ in sign_in_log.newest(db, 9)} == {64}


def test_refusals_go_away_with_the_account(client, db, normal_user, admin_user):
    sign_in_log.record(db, normal_user["user"], "password", address="a", agent="")
    assert client.delete(f"{ADMIN}/users/{normal_user['user'].id}", headers=admin_user["headers"]).status_code == 200
    assert sign_in_log.count(db) == 0


# ── Attempts ────────────────────────────────────────────────────────────────

def test_everything_a_student_has_tried(client, db, normal_user, admin_user):
    person, staff = normal_user["user"].id, admin_user["headers"]
    now = utc_now()
    db.add_all([
        ChallengeAttempt(user_id=person, challenge_id="APPSEC_NVD_001", attempts_count=3, is_success=True, clean_code_score=90,
                         time_to_solve_seconds=600, last_successful_code="print('<b>')", updated_at=now),
        ChallengeAttempt(user_id=person, challenge_id="REMOVED_LAB", attempts_count=7, updated_at=now - timedelta(days=1)),
        ChallengeAttempt(user_id=person, challenge_id="APPSEC_NVD_002", attempts_count=0, updated_at=now - timedelta(days=2)),
        ChallengeAttempt(user_id=admin_user["user"].id, challenge_id="APPSEC_NVD_001", attempts_count=1, updated_at=now - timedelta(days=3)),
    ])
    db.commit()
    rows = client.get(f"{ADMIN}/attempts?user_id={person}", headers=staff).json()
    assert [(row["challenge_id"], row["attempts"], row["solved"], row["has_code"]) for row in rows] == [
        ("APPSEC_NVD_001", 3, True, True), ("REMOVED_LAB", 7, False, False), ("APPSEC_NVD_002", 0, False, False)]
    assert rows[0]["title"] and rows[1]["title"] is None
    assert (rows[0]["score"], rows[0]["seconds"]) == (90, 600) and rows[0]["updated_at"].endswith("Z")
    everybody = client.get(f"{ADMIN}/attempts?challenge_id=APPSEC_NVD_001", headers=staff).json()
    assert [row["user"] for row in everybody] == ["testuser", "admin"]

    assert client.get(f"{ADMIN}/attempts/{rows[0]['id']}/code", headers=staff).json() == {"code": "print('<b>')"}
    assert client.get(f"{ADMIN}/attempts/{rows[1]['id']}/code", headers=staff).status_code == 404
    for question in ("", f"?user_id={person}&challenge_id=APPSEC_NVD_001"):
        assert client.get(f"{ADMIN}/attempts{question}", headers=staff).status_code == 422
    assert client.get(f"{ADMIN}/users/0", headers=staff).status_code == 404


def test_the_journal_names_whose_limit_was_changed(client, normal_user, admin_user, journal):
    number = normal_user["user"].id
    for people, limit in (([number], 50), ([number, admin_user["user"].id, 0], None)):
        assert client.put(f"{ADMIN}/mentor-limit", headers=admin_user["headers"], json={"user_ids": people, "limit": limit}).status_code == 200
    assert journal() == [("MENTOR_LIMIT", f"Mentor limit 50 for testuser (ID: {number})"),
                         ("MENTOR_LIMIT", "Mentor limit default for 2 operatives: admin, testuser")]


# ── Messages ────────────────────────────────────────────────────────────────

def send(client, admin_user, *people, subject="Exam on Monday", body="Bring your laptop."):
    return client.post(f"{ADMIN}/messages", headers=admin_user["headers"],
                       json={"user_ids": [user.id for user in people], "subject": subject, "body": body})


def test_a_message_reaches_the_student_who_can_answer_it(client, normal_user, admin_user, journal):
    student, staff = normal_user["headers"], admin_user["headers"]
    subject = "Exam on Monday " + "x" * 80
    assert send(client, admin_user, normal_user["user"], subject=subject).json()["sent"] == 1

    assert journal() == [("MESSAGE_SEND", f"Message '{subject}' to testuser (ID: {normal_user['user'].id})")]

    [ticket] = client.get("/api/v1/support", headers=student).json()["tickets"]
    assert (ticket["subject"], ticket["status"]) == (subject, "notice")
    [notice] = client.get("/api/v1/users/me/notices", headers=student).json()
    assert notice["href"] == f"/settings/support?ticket={ticket['id']}"
    assert "Exam on Monday" in notice["message"] and "…" in notice["message"]

    # It waits for nobody until the student answers.
    assert client.get("/api/v1/support?staff=true", headers=staff).json()["tickets"] == []
    assert client.get("/api/v1/support/pending-count", headers=staff).json() == {"count": 0}
    answer = client.post(f"/api/v1/support/{ticket['id']}/messages", headers=student, json={"body": "Which room?"}).json()
    assert [message["from_support"] for message in answer["messages"]] == [True, False]
    assert client.get("/api/v1/support/pending-count", headers=staff).json() == {"count": 1}
    assert client.get("/api/v1/support?staff=true", headers=staff).json()["tickets"][0]["id"] == ticket["id"]


def test_blocked_accounts_get_no_message_and_nonsense_is_refused(client, db, normal_user, admin_user):
    normal_user["user"].is_active = False
    db.commit()
    assert send(client, admin_user, normal_user["user"]).status_code == 409
    assert send(client, admin_user, normal_user["user"], admin_user["user"]).json()["sent"] == 1
    assert db.scalars(select(SupportTicket.user_id)).all() == [admin_user["user"].id]
    assert send(client, admin_user).status_code == 422
    for wrong in ({"subject": "  "}, {"body": ""}, {"subject": "x" * 121}, {"body": "x" * 4001}):
        assert send(client, admin_user, admin_user["user"], **wrong).status_code == 422


def test_another_notice_does_not_hide_a_message(client, db, normal_user, admin_user):
    student = normal_user["headers"]
    send(client, admin_user, normal_user["user"], subject="First")
    send(client, admin_user, normal_user["user"], subject="Second")
    notifications.enqueue(db, normal_user["user"], "rank", "3")
    db.commit()
    seen = []
    while items := client.get("/api/v1/users/me/notices", headers=student).json():
        seen.append(items[0]["message"])
        client.post(f"/api/v1/users/me/notices/{items[0]['id']}/read", headers=student)
    assert ["Second" in seen[0], "First" in seen[1], "#3" in seen[2], len(seen)] == [True, True, True, 3]


def test_a_message_is_also_mailed_unless_that_is_switched_off(db, normal_user, monkeypatch):
    from app.services.support import send_notice

    letters = []
    monkeypatch.setattr(notifications.settings, "SMTP_USER", "x")
    monkeypatch.setattr(notifications.settings, "SMTP_PASSWORD", "x")
    monkeypatch.setattr(notifications, "send_email", lambda *letter: letters.append(letter) or True)
    send_notice(db, [normal_user["user"]], "Exam", "On Monday")
    db.commit()
    notifications.deliver_email(db, utc_now() + timedelta(seconds=1))
    assert [(to, "Exam" in text) for to, _, text in letters] == [(normal_user["email"], True)]

    notifications.apply_preferences(db, normal_user["user"], {**notifications.DEFAULT_PREFERENCES, "email_messages": False})
    send_notice(db, [normal_user["user"]], "Exam", "On Tuesday")
    db.commit()
    notifications.deliver_email(db, utc_now() + timedelta(seconds=1))
    assert len(letters) == 1


# ── Copies of the database ──────────────────────────────────────────────────

@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(backups, "FOLDER", tmp_path / "backups")
    monkeypatch.delenv("S3_BACKUP_BUCKET", raising=False)
    return tmp_path / "backups"


@pytest.fixture
def site(tmp_path, folder, monkeypatch):
    """A database file of its own in the place of the one the site uses."""
    path = tmp_path / "site.db"
    own = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(own)
    monkeypatch.setattr(backups, "live_file", lambda: path)
    with Session(own) as db:
        db.add_all([User(id=1, username="boss", email="b@x.test", hashed_password="old", is_superuser=True),
                    User(id=2, username="ana", email="a@x.test", hashed_password="h", points=100, session_version=3),
                    User(id=3, username="leaver", email="l@x.test", hashed_password="h"),
                    AuditLog(user_id=1, action="USER_BAN", detail="before"),
                    PlatformSetting(key="max_login_attempts", value="7")])
        db.flush()
        db.add_all([ChallengeAttempt(user_id=2, challenge_id="A", attempts_count=4),
                    AccountSession(id="stolen", user_id=2, version=3, user_agent="", expires_at=utc_now() + timedelta(days=9)),
                    AccountNotification(user_id=2, kind="rank", detail="1", unread=True, email_pending=True)])
        db.commit()
    yield own
    own.dispose()


def change(site):
    """What happens after the copy was made."""
    with Session(site) as db:
        db.get(User, 1).hashed_password = "new"
        ana = db.get(User, 2)
        ana.points, ana.session_version = 900, 8
        db.delete(db.get(User, 3))
        db.add_all([User(id=4, username="newcomer", email="n@x.test", hashed_password="h"),
                    AuditLog(user_id=1, action="USER_DELETE", detail="after"),
                    FailedSignIn(user_id=2, reason="password", address="192.0.2.1", user_agent=""),
                    FailedSignIn(user_id=4, reason="password", address="192.0.2.2", user_agent="")])
        db.commit()


def test_a_copy_is_whole_private_and_listed(site, folder):
    path = backups.create()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    second = backups.create()
    assert second.name != path.name
    (folder / "notes.txt").write_text("x")
    (folder / "SEC_LAB_SNAP_1.db").write_text("x")
    (folder / "SEC_LAB_SNAP_20200101_000000.db").symlink_to(folder / "notes.txt")
    listed = backups.all_copies()
    assert [copy["name"] for copy in listed] == [second.name, path.name]
    assert listed[0]["size"] > 0 and listed[0]["created_at"].endswith("Z") and not listed[0]["automatic"]
    assert not list(folder.glob("*.part"))


@pytest.mark.parametrize("name", ["../site.db", "..%2Fsite.db", "notes.txt", "SEC_LAB_SNAP_20200101_000000.db/../x",
                                  "SEC_LAB_SNAP_20200101_000000.db\n", ".", ""])
def test_no_other_file_can_be_asked_for(site, folder, name):
    backups.create()
    (folder / "notes.txt").write_text("x")
    assert backups.find(name) is None


def test_what_a_copy_would_change_is_known_before(site):
    path = backups.create()
    change(site)
    difference = backups.compare(path, "boss")
    assert (difference["users"], difference["users_now"]) == (3, 3)
    assert (difference["lost"], difference["returned"], difference["you_administer"]) == (["newcomer"], ["leaver"], True)
    assert backups.compare(path, "newcomer")["you_administer"] is False


def test_restoring_brings_the_data_back_but_no_session_letter_or_lost_journal(site):
    path = backups.create()
    change(site)
    before = backups.restore(path, admin_id=1, admin_name="boss")
    site.dispose()
    with Session(site) as db:
        people = {user.username: user for user in db.scalars(select(User))}
        assert set(people) == {"boss", "ana", "leaver"}
        assert people["ana"].points == 100 and people["boss"].hashed_password == "old"
        assert min(user.session_version for user in people.values()) > 8  # no token from any time works
        assert db.scalars(select(AccountSession)).all() == []
        [notice] = db.scalars(select(AccountNotification))
        assert not notice.email_pending and not notice.unread
        journal = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
        assert [entry.action for entry in journal] == ["USER_BAN", "USER_DELETE", "DB_RESTORE"]
        assert path.name in journal[-1].detail and before.name in journal[-1].detail and journal[-1].username == "boss"
        assert db.scalars(select(FailedSignIn.user_id).order_by(FailedSignIn.id)).all() == [2, None]
    # And back again: the state before is a copy like the others.
    assert backups.all_copies()[0]["automatic"] or backups.all_copies()[1]["automatic"]
    backups.restore(before, admin_id=1, admin_name="boss")
    site.dispose()
    with Session(site) as db:
        assert db.get(User, 2).points == 900 and db.get(User, 4).username == "newcomer"
        assert len(db.scalars(select(AuditLog)).all()) == 4


def test_a_copy_from_an_older_version_gets_what_is_missing(site):
    path = backups.create()
    with sqlite3.connect(path) as old:
        old.executescript("ALTER TABLE users DROP COLUMN mentor_limit; ALTER TABLE users DROP COLUMN is_pro; DROP TABLE failed_sign_ins; DROP TABLE support_tickets;")
    backups.restore(path, admin_id=1, admin_name="boss")
    site.dispose()
    with Session(site) as db:
        assert db.get(User, 2).mentor_limit is None and db.get(User, 2).is_pro is False
        assert db.scalars(select(SupportTicket)).all() == [] and db.scalars(select(FailedSignIn)).all() == []


def spoil(path, how):
    if how == "text":
        path.write_text("not a database")
    elif how == "cut":
        path.write_bytes(path.read_bytes()[:9000])
    else:
        with sqlite3.connect(path) as copy:
            copy.executescript({
                "other": "DROP TABLE users;",
                "trigger": "CREATE TRIGGER t AFTER INSERT ON audit_logs BEGIN DELETE FROM users; END;",
                "nobody": "UPDATE users SET is_superuser = 0;",
            }[how])


@pytest.mark.parametrize("how,reason", [("text", "BACKUP_DAMAGED"), ("cut", "BACKUP_DAMAGED"), ("other", "BACKUP_DAMAGED"),
                                        ("trigger", "BACKUP_DAMAGED"), ("nobody", "BACKUP_WITHOUT_ADMIN")])
def test_a_bad_copy_changes_nothing(site, folder, how, reason):
    path = backups.create()
    change(site)
    spoil(path, how)
    with pytest.raises(backups.BadCopy, match=reason):
        backups.restore(path, admin_id=1, admin_name="boss")
    with Session(site) as db:
        assert db.get(User, 2).points == 900
    assert len(list(folder.iterdir())) == 1  # nothing is left behind


def test_a_busy_database_is_left_as_it_was(site, folder, tmp_path, monkeypatch):
    path = backups.create()
    change(site)
    monkeypatch.setattr(backups, "_PATIENCE", .3)
    with sqlite3.connect(tmp_path / "site.db", isolation_level=None) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises((TimeoutError, sqlite3.OperationalError)):
            backups.restore(path, admin_id=1, admin_name="boss")
        writer.execute("ROLLBACK")
    with Session(site) as db:
        assert db.get(User, 2).points == 900
    assert not list(folder.glob("*.part"))
    backups.restore(path, admin_id=1, admin_name="boss")  # and the next try is not in the way of the first


def test_a_copy_leaves_or_replaces_the_database_only_after_a_confirmation(client, admin_user, site, folder, journal, monkeypatch):
    staff = admin_user["headers"]
    name = client.post(f"{ADMIN}/system/backup", headers=staff).json()["filename"]
    path = f"{ADMIN}/system/backups/{name}"
    assert [copy["name"] for copy in client.get(f"{ADMIN}/system/backups", headers=staff).json()["copies"]] == [name]
    assert client.get(path, headers=staff).json()["you_administer"] is False  # "boss" does, "admin" is not in it

    for step in ("download", "restore", "delete"):
        for body in ({}, {"password": "wrong"}):
            refused = client.post(f"{path}/{step}", headers=staff, json=body)
            assert (refused.status_code, refused.json()["detail"]) == (400, "INCORRECT_CURRENT_PASSWORD")
    assert (folder / name).exists()

    monkeypatch.setattr("app.services.account_security.limit_attempts", lambda *_args, **_options: None)
    good = {"password": admin_user["password"]}
    missing = client.post(f"{ADMIN}/system/backups/{COPY}/download", headers=staff, json=good)
    assert (missing.status_code, missing.json()["detail"]) == (404, "BACKUP_NOT_FOUND")
    file = client.post(f"{path}/download", headers=staff, json=good)
    assert file.content == (folder / name).read_bytes() and file.content.startswith(b"SQLite format 3")
    assert file.headers["cache-control"] == "private, no-store" and name in file.headers["content-disposition"]
    assert client.post(f"{path}/delete", headers=staff, json=good).status_code == 200
    assert not (folder / name).exists()
    assert journal() == [("DB_BACKUP", f"Archived snapshot {name}"), ("DB_BACKUP_DOWNLOAD", f"Downloaded snapshot {name}"),
                         ("DB_BACKUP_DELETE", f"Deleted snapshot {name}")]


def test_the_second_factor_is_asked_for_too(client, db, admin_user, site, folder):
    secret = pyotp.random_base32()
    db.add(AccountAuthenticator(user_id=admin_user["user"].id, encrypted_secret=encrypt_authenticator(secret), last_counter=0))
    db.commit()
    name = backups.create().name
    path = f"{ADMIN}/system/backups/{name}/download"
    body = {"password": admin_user["password"]}
    assert client.post(path, headers=admin_user["headers"], json=body).json()["detail"] == "AUTHENTICATOR_CODE_REQUIRED"
    body["code"] = pyotp.TOTP(secret).now()
    assert client.post(path, headers=admin_user["headers"], json=body).status_code == 200
    assert client.post(path, headers=admin_user["headers"], json=body).status_code == 400  # a code works once


def test_restoring_over_the_site(client, admin_user, site, folder, monkeypatch):
    """The settings come from the copy, the site is closed meanwhile and the browser is signed out."""
    from app.api.v1.endpoints.admin import backups as endpoint

    for key in PLATFORM_CONFIG:
        monkeypatch.setitem(PLATFORM_CONFIG, key, PLATFORM_CONFIG[key])
    closed, cleaned = [], []
    monkeypatch.setattr(endpoint, "SessionLocal", lambda: Session(site))
    monkeypatch.setattr(endpoint.sandbox_manager, "cleanup_all", lambda: cleaned.append(True))
    original = backups.restore
    monkeypatch.setattr(backups, "restore", lambda *a, **k: closed.append(PLATFORM_CONFIG["maintenance_mode"]) or original(*a, **k))
    path = backups.create()
    change(site)
    PLATFORM_CONFIG["max_login_attempts"] = 12
    answer = client.post(f"{ADMIN}/system/backups/{path.name}/restore", headers=admin_user["headers"],
                         json={"password": admin_user["password"]})
    assert answer.status_code == 200 and answer.json()["before"].startswith("SEC_LAB_SAFE_")
    assert 'access_token=""' in answer.headers["set-cookie"]
    assert closed == [True] and cleaned == [True]
    assert (PLATFORM_CONFIG["maintenance_mode"], PLATFORM_CONFIG["max_login_attempts"]) == (False, 7)
    site.dispose()
    with Session(site) as db:
        assert db.get(User, 2).points == 100


def test_another_database_is_not_copied_here(client, admin_user, folder, monkeypatch):
    monkeypatch.setattr(backups, "live_file", lambda: None)
    assert client.get(f"{ADMIN}/system/backups", headers=admin_user["headers"]).json() == {"supported": False, "copies": []}
    refused = client.post(f"{ADMIN}/system/backup", headers=admin_user["headers"])
    assert (refused.status_code, refused.json()["detail"]) == (409, "BACKUP_UNSUPPORTED")
