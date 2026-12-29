"""Sign in and sign up with Google, against a stand-in that signs real ID tokens."""
import base64
import json
import re
import shutil
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pyotp
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.security import NO_PASSWORD, get_password_hash, verify_password
from app.crud import user as user_crud
from app.db.migrations import run_db_migrations
from app.models.user import AccountAuthenticator, User, UserSecurityEvent
from app.services import account_security, google_oidc
from app.services.platform_config import PLATFORM_CONFIG

GOOGLE = "/api/v1/auth/google"
LOGIN = "/api/v1/auth/login/access-token"
ME = "/api/v1/users/me"
SECURITY = ME + "/security"
CLIENT_ID = "1234-test.apps.googleusercontent.com"
KEY, FOREIGN_KEY = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
JWKS = {"keys": [{**jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True),
                  "kid": "test-key", "use": "sig", "alg": "RS256"}]}


class FakeGoogle:
    """Stands for the account chooser and the token endpoint."""

    def __init__(self):
        self.profile = {"sub": "110000000000000000001", "email": "person@gmail.com", "email_verified": True,
                        "name": "Gmail Person"}
        self.codes = {}

    def approve(self, query, *, key=KEY, **claims) -> str:
        """The person signs in. `claims` replaces what goes into the ID token; None leaves a claim out."""
        code = token_urlsafe(16)
        self.codes[code] = (query, key, claims)
        return code

    def token(self, endpoint, data=None, timeout=None):
        assert endpoint == google_oidc.TOKEN_ENDPOINT
        assert data["client_secret"] == "test-secret" and data["grant_type"] == "authorization_code"
        request = httpx.Request("POST", endpoint)
        if data["code"] not in self.codes:
            return httpx.Response(400, json={"error": "invalid_grant"}, request=request)
        query, key, changes = self.codes.pop(data["code"])  # a code works once
        assert data["redirect_uri"] == query["redirect_uri"]
        digest = sha256(data["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == query["code_challenge"]
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "azp": CLIENT_ID, "iat": now,
                  "exp": now + 3600, "nonce": query["nonce"], **self.profile, **changes}
        claims = {name: value for name, value in claims.items() if value is not None}
        id_token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test-key"})
        return httpx.Response(200, json={"id_token": id_token, "access_token": "unused"}, request=request)


@pytest.fixture(autouse=True)
def restore_config():
    original = dict(PLATFORM_CONFIG)
    yield
    PLATFORM_CONFIG.update(original)


@pytest.fixture
def google(client, monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(settings, "GOOGLE_REDIRECT_URI", "")
    monkeypatch.setattr(settings, "COOKIE_SECURE", False)  # the test client talks plain HTTP
    monkeypatch.setattr(google_oidc.httpx, "post", fake.token)
    monkeypatch.setattr(google_oidc._keys, "fetch_data", lambda: JWKS)
    monkeypatch.setattr(google_oidc._keys, "jwk_set_cache", None)
    monkeypatch.setattr("app.services.account_security._rate_window", lambda: 1)
    client.headers["Origin"] = "http://testserver"  # what a browser sends with a page's own request
    return fake


def _question(url) -> dict:
    assert url.startswith(google_oidc.AUTHORIZATION_ENDPOINT + "?")
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def _begin(client) -> dict:
    response = client.get(GOOGLE + "/start", follow_redirects=False)
    assert response.status_code == 303, response.text
    return _question(response.headers["location"])


def _answer(client, google, query, **options):
    return client.get(GOOGLE + "/callback", params={"state": query["state"], "code": google.approve(query, **options)},
                      follow_redirects=False)


def _landing(response) -> str:
    assert response.status_code == 303, response.text
    return response.headers["location"]


def _sign_in(client, google, **options) -> str:
    return _landing(_answer(client, google, _begin(client), **options))


def _linked(db, account, sub="110000000000000000001"):
    account["user"].google_sub = sub
    db.commit()
    return account["user"]


def _require_authenticator(db, user) -> str:
    secret = pyotp.random_base32()
    db.add(AccountAuthenticator(user_id=user.id, last_counter=0,
                                encrypted_secret=account_security.encrypt_authenticator(secret)))
    db.commit()
    return secret


def _new_google_account(client, google, username="gperson") -> dict:
    assert _sign_in(client, google) == "/register?google=1"
    response = client.post(GOOGLE + "/register", json={"username": username})
    assert response.status_code == 200, response.text
    return response.json()


def _confirm_with_google(client, google):
    start = client.post(SECURITY + "/google/reauth")
    assert start.status_code == 200, start.text
    query = _question(start.json()["url"])
    assert query["login_hint"] == google.profile["sub"]
    return _landing(_answer(client, google, query))


def test_start_sends_state_nonce_and_a_pkce_challenge(client, google):
    response = client.get(GOOGLE + "/start", follow_redirects=False)
    query = _question(response.headers["location"])
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == "http://testserver/api/v1/auth/google/callback"
    assert (query["response_type"], query["scope"]) == ("code", "openid email profile")
    assert query["code_challenge_method"] == "S256"
    assert min(len(query["state"]), len(query["nonce"]), len(query["code_challenge"])) >= 40
    cookie = response.headers["set-cookie"].lower()
    assert "google_flow=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "path=/api/v1/auth/google" in cookie
    assert _begin(client)["state"] != query["state"]


def test_a_public_address_can_be_given_for_the_redirect(client, google, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_REDIRECT_URI", "https://lab.example.com/api/v1/auth/google/callback")
    assert _begin(client)["redirect_uri"] == "https://lab.example.com/api/v1/auth/google/callback"


def test_nothing_is_offered_until_google_is_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    assert client.get(GOOGLE + "/start", follow_redirects=False).status_code == 404
    for page in ("/login", "/register"):
        assert "/api/v1/auth/google/start" not in client.get(page).text


def test_the_button_is_shown_once_google_is_configured(client, google):
    for page in ("/login", "/register"):
        assert "/api/v1/auth/google/start" in client.get(page).text


def test_a_new_person_picks_a_name_and_gets_an_account(client, db, google):
    assert _sign_in(client, google) == "/register?google=1"
    assert db.scalar(select(User).where(User.email == "person@gmail.com")) is None
    details = client.get(GOOGLE + "/signup").json()
    assert details == {"email": "person@gmail.com", "full_name": "Gmail Person", "username": "person"}

    assert client.post(GOOGLE + "/register", json={"username": "no spaces"}).status_code == 422
    response = client.post(GOOGLE + "/register", json={"username": "gperson"})
    assert response.status_code == 200 and response.json().keys() == {"token_type", "expires_in"}
    profile = client.get(ME).json()
    assert (profile["username"], profile["email"], profile["full_name"]) == ("gperson", "person@gmail.com", "Gmail Person")
    assert (profile["has_password"], profile["google_linked"]) == (False, True)
    user = user_crud.get_by_username(db, "gperson")
    assert (user.google_sub, user.hashed_password) == (google.profile["sub"], NO_PASSWORD)
    assert client.post(GOOGLE + "/register", json={"username": "second"}).json()["detail"] == "GOOGLE_SIGN_IN_EXPIRED"
    for password in (NO_PASSWORD, "password123"):
        refused = client.post(LOGIN, data={"username": "gperson", "password": password})
        assert refused.json()["detail"] == "Incorrect username or password"
    assert not verify_password(NO_PASSWORD, NO_PASSWORD)


def test_a_full_name_left_empty_stays_empty(client, db, google):
    assert _sign_in(client, google) == "/register?google=1"
    assert client.post(GOOGLE + "/register", json={"username": "gperson", "full_name": " "}).status_code == 200
    assert client.get(ME).json()["full_name"] is None


def test_an_account_without_a_password_can_be_deleted(client, db, google):
    _new_google_account(client, google)
    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    assert client.post(SECURITY + "/delete", json={}).json() == {"status": "deleted"}
    assert user_crud.get_by_username(db, "gperson") is None
    assert _sign_in(client, google) == "/register?google=1"  # the Google account is free again


def test_a_taken_name_does_not_lose_the_google_step(client, db, google, normal_user):
    assert _sign_in(client, google) == "/register?google=1"
    taken = client.post(GOOGLE + "/register", json={"username": normal_user["username"]})
    assert taken.status_code == 400
    assert client.post(GOOGLE + "/register", json={"username": "gperson"}).status_code == 200


def test_the_account_is_found_by_sub_not_by_address(client, db, google, normal_user):
    _linked(db, normal_user)
    assert _sign_in(client, google, email="renamed@gmail.com") == "/login?google=ok"
    assert client.get(ME).json()["username"] == normal_user["username"]


def test_an_existing_address_is_never_linked_automatically(client, db, google, normal_user):
    result = _sign_in(client, google, email=normal_user["email"].upper())
    assert result == "/login?google=GOOGLE_ACCOUNT_EXISTS"
    db.refresh(normal_user["user"])
    assert normal_user["user"].google_sub is None
    assert "access_token" not in client.cookies and client.get(ME).status_code == 401


def test_closing_registration_stops_new_accounts_only(client, db, google, normal_user):
    assert _sign_in(client, google) == "/register?google=1"  # started while it was open
    PLATFORM_CONFIG["allow_registration"] = False
    assert client.post(GOOGLE + "/register", json={"username": "gperson"}).json()["detail"] == "REGISTRATION_DISABLED"
    assert _sign_in(client, google) == "/login?google=REGISTRATION_DISABLED"
    assert user_crud.get_by_username(db, "gperson") is None
    _linked(db, normal_user)
    assert _sign_in(client, google) == "/login?google=ok"


def test_a_banned_account_stays_banned(client, db, google, normal_user):
    _linked(db, normal_user).is_active = False
    db.commit()
    assert _sign_in(client, google) == "/login?google=ACCOUNT_INACTIVE"
    assert "access_token" not in client.cookies


def test_the_authenticator_is_still_required(client, db, google, normal_user):
    user = _linked(db, normal_user)
    secret = _require_authenticator(db, user)
    assert _sign_in(client, google) == "/login?google=MFA_REQUIRED_TOTP"
    assert "access_token" not in client.cookies and client.get(ME).status_code == 401
    now = int(time.time())
    wrong = next(code for code in ("000000", "111111", "222222", "333333")
                 if code not in {pyotp.TOTP(secret).at(now + step) for step in (-30, 0, 30, 60)})
    assert client.post(GOOGLE + "/mfa", json={"code": wrong}).json()["detail"] == "INVALID_MFA_CODE"
    done = client.post(GOOGLE + "/mfa", json={"code": pyotp.TOTP(secret).at(now)})
    assert done.status_code == 200 and done.json().keys() == {"token_type", "expires_in"}
    assert client.get(ME).json()["username"] == user.username
    assert client.post(GOOGLE + "/mfa", json={"code": "000000"}).json()["detail"] == "GOOGLE_SIGN_IN_EXPIRED"


def test_the_emailed_code_is_still_required(client, db, google, normal_user, monkeypatch):
    letters = []
    monkeypatch.setattr("app.core.email.send_email", lambda *letter: not letters.append(letter))
    monkeypatch.setattr(settings, "SMTP_USER", "mailer@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-only")
    user = _linked(db, normal_user)
    user.is_mfa_enabled = True
    db.commit()
    assert _sign_in(client, google) == "/login?google=MFA_REQUIRED"
    assert client.get(ME).status_code == 401
    code = re.search(r"\d{6}", letters[-1][2])[0]
    assert client.post(GOOGLE + "/mfa", json={"code": code}).status_code == 200
    assert client.get(ME).json()["username"] == user.username


def test_signing_out_everywhere_cancels_a_half_done_sign_in(client, db, google, normal_user):
    user = _linked(db, normal_user)
    _require_authenticator(db, user)
    assert _sign_in(client, google) == "/login?google=MFA_REQUIRED_TOTP"
    user.session_version += 1
    db.commit()
    assert client.post(GOOGLE + "/mfa", json={"code": "000000"}).json()["detail"] == "GOOGLE_SIGN_IN_EXPIRED"


def test_maintenance_still_lets_an_administrator_sign_in(client, db, google, admin_user):
    _linked(db, admin_user)
    PLATFORM_CONFIG["maintenance_mode"] = True
    assert _sign_in(client, google) == "/login?google=ok"
    assert client.get(ME).json()["is_superuser"] is True


def test_an_answer_is_accepted_once_and_only_in_the_browser_that_asked(client, db, google, normal_user):
    _linked(db, normal_user)

    def answer(params):
        return _landing(client.get(GOOGLE + "/callback", params=params, follow_redirects=False))

    query = _begin(client)
    forged = {"state": "forged", "code": google.approve(query)}
    assert answer(forged) == "/login?google=GOOGLE_SIGN_IN_FAILED"

    query = _begin(client)
    params = {"state": query["state"], "code": google.approve(query)}
    flow = client.cookies["google_flow"]
    client.cookies.clear()  # another browser has the address but not the cookie
    assert answer(params) == "/login?google=GOOGLE_SIGN_IN_EXPIRED"
    client.cookies.set("google_flow", flow)
    assert answer(params) == "/login?google=ok"
    client.cookies.clear()
    client.cookies.set("google_flow", flow)
    assert answer(params) == "/login?google=GOOGLE_SIGN_IN_EXPIRED"


@pytest.mark.parametrize("options, result", [
    ({"key": FOREIGN_KEY}, "GOOGLE_SIGN_IN_FAILED"),
    ({"iss": "https://accounts.example.com"}, "GOOGLE_SIGN_IN_FAILED"),
    ({"aud": "another-client"}, "GOOGLE_SIGN_IN_FAILED"),
    ({"azp": "another-client"}, "GOOGLE_SIGN_IN_FAILED"),
    ({"exp": int(time.time()) - 600}, "GOOGLE_SIGN_IN_FAILED"),
    ({"nonce": "from-another-request"}, "GOOGLE_SIGN_IN_FAILED"),
    ({"nonce": None}, "GOOGLE_SIGN_IN_FAILED"),
    ({"sub": None}, "GOOGLE_SIGN_IN_FAILED"),
    ({"email_verified": False}, "GOOGLE_EMAIL_UNVERIFIED"),
    ({"email_verified": "false"}, "GOOGLE_EMAIL_UNVERIFIED"),
    ({"email_verified": None}, "GOOGLE_EMAIL_UNVERIFIED"),
])
def test_an_id_token_that_cannot_be_trusted_is_refused(client, db, google, normal_user, options, result):
    _linked(db, normal_user)
    assert _sign_in(client, google, **options) == f"/login?google={result}"
    assert "access_token" not in client.cookies and client.get(ME).status_code == 401


@pytest.mark.parametrize("claims", [{"iss": "accounts.google.com"}, {"email_verified": "true"}, {"azp": None}])
def test_the_forms_google_documents_are_accepted(client, db, google, normal_user, claims):
    _linked(db, normal_user)
    assert _sign_in(client, google, **claims) == "/login?google=ok"


def test_a_cancelled_or_broken_exchange_signs_nobody_in(client, google):
    query = _begin(client)
    cancelled = client.get(GOOGLE + "/callback", params={"state": query["state"], "error": "access_denied"},
                           follow_redirects=False)
    assert _landing(cancelled) == "/login?google=GOOGLE_CANCELLED"
    query = _begin(client)
    broken = client.get(GOOGLE + "/callback", params={"state": query["state"], "code": "never-issued"},
                        follow_redirects=False)
    assert _landing(broken) == "/login?google=GOOGLE_SIGN_IN_FAILED"
    assert client.get(ME).status_code == 401


def _password_session(client, account):
    """Sign in as the pages do: the answer leaves the session in a cookie."""
    response = client.post(LOGIN, data={"username": account["username"], "password": account["password"]})
    assert response.status_code == 200


def test_connecting_google_needs_the_password(client, db, google, normal_user):
    _password_session(client, normal_user)
    wrong = client.post(SECURITY + "/google/link", json={"password": "not-it-at-all"})
    assert wrong.json()["detail"] == "INCORRECT_CURRENT_PASSWORD"
    start = client.post(SECURITY + "/google/link", json={"password": normal_user["password"]})
    query = _question(start.json()["url"])
    assert _landing(_answer(client, google, query)) == "/settings/security?google=ok"
    db.refresh(normal_user["user"])
    assert normal_user["user"].google_sub == google.profile["sub"]
    assert db.scalar(select(UserSecurityEvent.id).where(UserSecurityEvent.action == "google_linked"))
    overview = client.get(SECURITY).json()
    assert overview["google"] == {"available": True, "linked": True} and overview["has_password"] is True
    again = client.post(SECURITY + "/google/link", json={"password": normal_user["password"]})
    assert again.json()["detail"] == "GOOGLE_ALREADY_CONNECTED"


def test_a_google_account_belongs_to_one_account(client, db, google, normal_user, admin_user):
    _linked(db, admin_user)
    _password_session(client, normal_user)
    start = client.post(SECURITY + "/google/link", json={"password": normal_user["password"]})
    result = _landing(_answer(client, google, _question(start.json()["url"])))
    assert result == "/settings/security?google=GOOGLE_ALREADY_LINKED"
    db.refresh(normal_user["user"])
    assert normal_user["user"].google_sub is None


def test_connecting_stops_if_the_session_changed(client, db, google, normal_user):
    _password_session(client, normal_user)
    start = client.post(SECURITY + "/google/link", json={"password": normal_user["password"]})
    _password_session(client, normal_user)  # another session by the time Google answers
    result = _landing(_answer(client, google, _question(start.json()["url"])))
    assert result == "/settings/security?google=SECURITY_SIGN_IN_AGAIN"
    db.refresh(normal_user["user"])
    assert normal_user["user"].google_sub is None


def test_disconnecting_needs_a_password_to_remain(client, db, google, normal_user):
    _linked(db, normal_user)
    _password_session(client, normal_user)
    wrong = client.post(SECURITY + "/google/unlink", json={"password": "not-it-at-all"})
    assert wrong.json()["detail"] == "INCORRECT_CURRENT_PASSWORD"
    assert client.post(SECURITY + "/google/unlink", json={"password": normal_user["password"]}).status_code == 200
    db.refresh(normal_user["user"])
    assert normal_user["user"].google_sub is None

    client.cookies.clear()
    _new_google_account(client, google)
    refused = client.post(SECURITY + "/google/unlink", json={})
    assert refused.status_code == 409 and refused.json()["detail"] == "SET_PASSWORD_FIRST"


def test_a_google_account_disconnects_once_it_has_a_password(client, db, google):
    _new_google_account(client, google)
    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    assert client.put(ME, json={"password": "a-new-password-1"}).status_code == 200  # ends every session
    client.cookies.clear()
    assert client.post(LOGIN, data={"username": "gperson", "password": "a-new-password-1"}).status_code == 200
    assert client.post(SECURITY + "/google/unlink", json={"password": "a-new-password-1"}).status_code == 200
    assert user_crud.get_by_username(db, "gperson").google_sub is None


# The page script on its own, with just enough of a browser to click the button and send the dialog.
_DISCONNECT_CLICK = """
const elements = {}, posted = [];
function element(id = '') {
    const listeners = {};
    return {
        id, hidden: false, disabled: false, open: false, value: '', textContent: '', dataset: {},
        classList: { add() {}, remove() {}, replace() {} },
        addEventListener(type, run, options) { (listeners[type] ||= []).push({ run, once: options?.once }); },
        async dispatch(type) {
            for (const listener of [...(listeners[type] || [])]) {
                if (listener.once) listeners[type].splice(listeners[type].indexOf(listener), 1);
                await listener.run({ preventDefault() {}, currentTarget: this });
            }
        },
        click() { return this.disabled ? null : this.dispatch('click'); },  // as a browser does
        showModal() { this.open = true; },
        close() { this.open = false; setTimeout(() => this.dispatch('close')); },
        focus() { globalThis.focused = this.id; },
        append() {}, replaceChildren() {}, reset() {}, scrollIntoView() {}, querySelector: () => element(),
    };
}
const overview = {
    has_password: HAS_PASSWORD, method: null, google: { available: true, linked: true }, sessions: [],
    privacy: { profile_visible: true }, account_deletion_disabled: false,
};
const $ = id => elements[id] ||= element(id);
globalThis.document = { getElementById: $, createElement: () => element() };
globalThis.ui = new Proxy({ errors: {} }, { get: (texts, name) => texts[name] ?? name });
globalThis.window = { addEventListener() {} };
globalThis.location = { search: '' };
globalThis.BroadcastChannel = class { addEventListener() {} };
globalThis.fetch = async (url, options) => {
    if (options.method !== 'GET') posted.push(url);
    return { ok: true, json: async () => overview };
};

const page = await import(MODULE);
page.initAccountSecurity();
await page.loadAccountSecurity();
await $('security-google-disconnect').click();
const asked = {
    open: $('account-security-dialog').open,
    explains: $('account-security-dialog-instructions').textContent,
    button: $('account-security-dialog-submit').textContent,
};
await $('account-security-dialog-form').dispatch('submit');
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({ ...asked, posted, focused: globalThis.focused ?? null }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("has_password, expected", [
    (True, {"open": True, "explains": "", "button": "security_google_disconnect",
            "posted": ["/api/v1/users/me/security/google/unlink"], "focused": None}),
    # It used to be disabled, looking like any other button, and a click did nothing.
    (False, {"open": True, "explains": "security_google_only", "button": "security_set_password",
             "posted": [], "focused": "new-password-input"}),
])
def test_the_disconnect_button_always_answers(has_password, expected):
    module = Path(__file__).resolve().parents[1] / "app/static/js/pages/accountSecurity.js"
    script = (_DISCONNECT_CLICK.replace("HAS_PASSWORD", json.dumps(has_password))
              .replace("MODULE", json.dumps(module.as_uri())))
    output = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True,
                            timeout=30)
    assert json.loads(output.stdout) == expected


def test_without_a_password_google_confirms_sensitive_actions(client, db, google):
    _new_google_account(client, google)
    for path, body in (("/export", {}), ("/delete", {}), ("/authenticator/options", {})):
        assert client.post(SECURITY + path, json=body).json()["detail"] == "GOOGLE_REAUTH_REQUIRED", path
    assert client.put(ME, json={"password": "a-new-password-1"}).json()["detail"] == "GOOGLE_REAUTH_REQUIRED"
    assert client.get(SECURITY + "/google/reauth").json() == {"confirmed": False}

    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    assert client.get(SECURITY + "/google/reauth").json() == {"confirmed": True}
    assert client.post(SECURITY + "/export", json={}).json()["profile"]["google_sub"] == google.profile["sub"]
    assert client.put(ME, json={"password": "a-new-password-1"}).status_code == 200  # ends every session
    assert client.get(ME).status_code == 401
    assert client.post(LOGIN, data={"username": "gperson", "password": "a-new-password-1"}).status_code == 200


def test_once_there_is_a_password_it_is_what_confirms(client, db, google):
    _new_google_account(client, google)
    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    user_crud.get_by_username(db, "gperson").hashed_password = get_password_hash("set-elsewhere-1")
    db.commit()
    assert client.post(SECURITY + "/export", json={}).json()["detail"] == "INCORRECT_CURRENT_PASSWORD"
    assert client.post(SECURITY + "/google/reauth").json()["detail"] == "USE_YOUR_PASSWORD"


def test_another_google_account_confirms_nothing(client, google):
    _new_google_account(client, google)
    start = client.post(SECURITY + "/google/reauth")
    result = _landing(_answer(client, google, _question(start.json()["url"]), sub="999"))
    assert result == "/google/done?google=GOOGLE_REAUTH_MISMATCH"
    assert client.post(SECURITY + "/export", json={}).json()["detail"] == "GOOGLE_REAUTH_REQUIRED"


def test_a_confirmation_belongs_to_one_session(client, google):
    _new_google_account(client, google)
    first = client.cookies["access_token"]
    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    client.cookies.clear()
    assert _sign_in(client, google) == "/login?google=ok"
    assert client.post(SECURITY + "/export", json={}).json()["detail"] == "GOOGLE_REAUTH_REQUIRED"
    client.cookies.clear()
    client.cookies.set("access_token", first)
    assert client.post(SECURITY + "/export", json={}).status_code == 200


def test_the_confirmation_does_not_replace_the_second_factor(client, db, google):
    _new_google_account(client, google)
    _require_authenticator(db, user_crud.get_by_username(db, "gperson"))
    assert _confirm_with_google(client, google) == "/google/done?google=ok"
    assert client.post(SECURITY + "/export", json={}).json()["detail"] == "AUTHENTICATOR_CODE_REQUIRED"


def test_an_older_database_gets_the_column_and_keeps_one_link_per_google_account(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/old.db")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR, email VARCHAR)"))
        connection.execute(text("INSERT INTO users (username, email) VALUES ('old', 'old@example.com')"))
    run_db_migrations(engine)
    run_db_migrations(engine)  # a second start changes nothing
    assert "google_sub" in {column["name"] for column in inspect(engine).get_columns("users")}
    with engine.begin() as connection:
        assert connection.execute(text("SELECT google_sub FROM users")).scalar() is None
        connection.execute(text("INSERT INTO users (username, google_sub) VALUES ('a', '1')"))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("INSERT INTO users (username, google_sub) VALUES ('b', '1')"))
    engine.dispose()
