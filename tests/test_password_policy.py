import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest
from passlib.hash import bcrypt

from app.core.email import issue_code
from app.core.security import get_password_hash, require_valid_password, verify_password

GOOD = ["password1", "ab cd ef 1", "გრძელიპაროლი7", "a1" * 50]
# No form can send these, but a script can. The third is short in characters and long in bytes.
UNUSABLE = ["pass\x00word1", "\ud800password1", "ა1" * 2000, "a1" * 500_000]
BAD = ["", " ", "a", "abc1", "        1", "onlyletters", "1234567890", "a1" * 51]


def accepted(password: str) -> bool:
    try:
        return require_valid_password(password) == password
    except ValueError:
        return False


def test_policy_is_the_same_on_the_server_and_in_the_forms():
    assert [accepted(p) for p in GOOD + BAD] == [True] * len(GOOD) + [False] * len(BAD)
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "app/static/js/utils/passwordPolicy.js"
    script = (f"import {{ isValidPassword }} from 'file://{module}';"
              f"console.log(JSON.stringify({json.dumps(GOOD + BAD)}.map(isValidPassword)));")
    output = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(output.stdout) == [accepted(p) for p in GOOD + BAD]


@pytest.mark.parametrize("password", BAD)
def test_weak_passwords_are_refused_everywhere(client, db, normal_user, monkeypatch, password):
    codes = []
    monkeypatch.setattr("app.core.email.send_email_otp", lambda email, code: not codes.append(code))
    registration = {"username": "newcomer", "email": "newcomer@example.com", "password": password}
    assert client.post("/api/v1/auth/register", json=registration).status_code == 422
    change = {"password": password, "current_password": normal_user["password"]}
    assert client.put("/api/v1/users/me", headers=normal_user["headers"], json=change).status_code == 422
    issue_code(db, normal_user["user"], "reset")
    reset = {"account": normal_user["username"], "code": codes[0], "new_password": password}
    assert client.post("/api/v1/auth/password-reset/confirm", json=reset).status_code == 400
    assert verify_password(normal_user["password"], normal_user["user"].hashed_password)


def test_password_change_needs_the_current_one(client, normal_user):
    def change(**fields):
        return client.put("/api/v1/users/me", headers=normal_user["headers"], json={"password": "changed-456", **fields})

    assert change().status_code == 400
    assert change(current_password="wrong").status_code == 400
    assert change(current_password=normal_user["password"]).status_code == 200
    assert verify_password("changed-456", normal_user["user"].hashed_password)


def test_every_character_counts_and_older_hashes_still_work():
    long = "a1" * 45
    assert verify_password(long, get_password_hash(long))
    assert not verify_password(long[:-1] + "2", get_password_hash(long))
    assert verify_password("old", bcrypt.hash("old"))


@pytest.mark.parametrize("password", UNUSABLE)
@pytest.mark.parametrize("make_hash", [bcrypt.hash, get_password_hash])
def test_a_password_that_cannot_be_hashed_is_only_a_wrong_password(client, db, normal_user, password, make_hash):
    normal_user["user"].hashed_password = make_hash(normal_user["password"])
    db.commit()
    with pytest.raises(ValueError):
        require_valid_password(password)
    form = f"username={normal_user['username']}&password=".encode() + quote(password, errors="surrogatepass").encode()
    signed_in = client.post("/api/v1/auth/login/access-token", content=form,
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert signed_in.status_code == 400
    for method, path, field in [("PUT", "/users/me", "current_password"), ("POST", "/users/me/security/export", "password"),
                                ("POST", "/users/me/security/delete", "password")]:
        # json.dumps escapes the surrogate, which the client's own encoder refuses to send.
        body = json.dumps({field: password, "password": "changed-456"} if method == "PUT" else {field: password})
        refused = client.request(method, f"/api/v1{path}", headers=normal_user["headers"], content=body)
        assert refused.status_code in (400, 422), path


def test_refused_forms_do_not_repeat_what_was_sent(client):
    registration = {"username": "newcomer", "email": "newcomer@example.com", "password": "secretpart"}
    refused = client.post("/api/v1/auth/register", json=registration)
    assert refused.status_code == 422
    assert "PASSWORD_REQUIREMENTS" in refused.json()["detail"][0]["msg"]
    assert registration["password"] not in refused.text
