"""The web pages authenticate with an HttpOnly cookie, so scripts never see the credential."""
from pathlib import Path

import pytest

LOGIN = "/api/v1/auth/login/access-token"
ME = "/api/v1/users/me"
APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def browser(client, normal_user, monkeypatch):
    # The test client talks plain HTTP, so the Secure flag would hide the cookie from it.
    monkeypatch.setattr("app.api.v1.endpoints.auth.settings.COOKIE_SECURE", False)
    response = client.post(LOGIN, data={"username": normal_user["username"], "password": normal_user["password"]})
    assert response.status_code == 200
    assert "httponly" in response.headers["set-cookie"].lower()
    return client


def test_cookie_alone_signs_the_page_in(browser, normal_user):
    assert browser.get(ME).json()["username"] == normal_user["username"]
    browser.cookies.clear()
    assert browser.get(ME).status_code == 401


def test_renewing_the_cookie_does_not_reveal_it(browser):
    renewed = browser.post("/api/v1/auth/refresh")
    assert renewed.status_code == 200
    assert "access_token" in renewed.cookies
    assert renewed.json().keys() == {"token_type", "expires_in"}
    assert renewed.json()["expires_in"] > 0


def test_signing_out_ends_the_cookie_session(browser):
    cookie = browser.cookies["access_token"]
    assert browser.post("/api/v1/auth/logout").status_code == 200
    browser.cookies.set("access_token", cookie)
    assert browser.get(ME).status_code == 401


@pytest.mark.parametrize("headers, allowed", [
    ({"Sec-Fetch-Site": "same-origin", "Origin": "http://testserver"}, True),
    ({"Origin": "http://testserver"}, True),
    ({}, True),
    ({"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"}, False),
    ({"Sec-Fetch-Site": "same-site", "Origin": "http://other.testserver"}, False),
    ({"Origin": "https://evil.example"}, False),
    ({"Origin": "null"}, False),
    ({"Origin": "http://testserver:9000"}, False),
])
@pytest.mark.parametrize("path", [ME, "/api/v1/admin/settings", "/api/v1/lab/start"])
def test_other_sites_cannot_use_the_cookie(browser, path, headers, allowed):
    refused = browser.post(path, headers=headers).json().get("detail") == "Cross-site request refused."
    assert refused is not allowed


def test_api_clients_with_a_header_are_not_affected(client, normal_user):
    headers = {**normal_user["headers"], "Origin": "https://tool.example"}
    assert client.put(ME, headers=headers, json={"full_name": "Tool"}).status_code == 200


def test_pages_do_not_store_or_send_the_credential():
    sources = [*APP.glob("static/js/**/*.js"), *APP.glob("templates/**/*.html")]
    for source in sources:
        text = source.read_text(encoding="utf-8")
        assert "setItem('token'" not in text and "Bearer" not in text, source
