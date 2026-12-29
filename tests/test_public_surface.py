"""What a visitor without an account can reach, and what an account may read."""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.api import deps
from app.api.v1.endpoints import infrasec
from app.core.config import settings
from app.main import app, create_app
from app.services import log_feed

# Signing in, and answers that are the same for everyone and cost nothing.
PUBLIC = {
    "/auth/login/access-token", "/auth/passkey/options", "/auth/passkey/confirm", "/auth/register", "/auth/register/confirm",
    "/auth/password-reset/request", "/auth/password-reset/confirm",
    # Each answers only the browser that holds the cookie of a Google flow it started.
    "/auth/google/start", "/auth/google/callback", "/auth/google/mfa", "/auth/google/signup", "/auth/google/register",
    "/lab/challenges", "/system/announcement", "/system/cve/{cwe_id}",
}


@pytest.mark.parametrize("dev_mode,status", [(True, 200), (False, 404)])
def test_api_description_exists_only_in_development(monkeypatch, dev_mode, status):
    monkeypatch.setattr(settings, "DEV_MODE", dev_mode)
    site = TestClient(create_app())
    for path in ("/docs", "/redoc", "/api/v1/openapi.json"):
        assert site.get(path).status_code == status, path


def test_server_statistics_are_for_administrators(client, normal_user, admin_user):
    url = "/api/v1/system/stats"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=normal_user["headers"]).status_code == 403
    assert "cpu" in client.get(url, headers=admin_user["headers"]).json()


def test_every_other_api_operation_needs_a_session(client):
    seen = set()
    for path, operations in app.openapi()["paths"].items():
        name = path.removeprefix("/api/v1")
        if name == path:
            continue  # a page or the health check
        seen.add(name)
        if name in PUBLIC:
            continue
        for method in operations:
            response = client.request(method, re.sub(r"{\w+}", "1", path))
            assert response.status_code == 401, (method, path)
    assert PUBLIC < seen


@pytest.mark.parametrize("path", ["infrasec/curriculum", "infrasec/live-feed-status", "infrasec/archive-feed",
                                  "appsec/curriculum", "appsec/intel/cwe/CWE-89"])
def test_catalogs_and_feeds_have_a_limit_for_each_account(client, normal_user, admin_user, monkeypatch, path):
    monkeypatch.setattr(deps, "FEED_REQUESTS_PER_WINDOW", 2)
    monkeypatch.setattr(infrasec, "_fetch_cisa_kev", unreachable)

    def read(account):
        return client.get(f"/api/v1/{path}", headers=account["headers"]).status_code

    assert [read(normal_user) for _ in range(3)] == [200, 200, 429]
    assert read(admin_user) == 200


async def unreachable():
    raise ConnectionError("CISA is down")


@pytest.fixture
def log_socket(client, db, monkeypatch):
    # The test keeps one open transaction, so the session check has to share its connection.
    monkeypatch.setattr("app.api.v1.endpoints.admin.shared.SessionLocal", sessionmaker(bind=db.connection()))

    def connect(account=None, **headers):
        client.cookies.clear()
        if account:
            client.cookies.set(deps.SESSION_COOKIE, account["token"])
        return client.websocket_connect("/ws/logs", headers=headers)

    yield connect
    client.cookies.clear()


def refused(connection):
    with pytest.raises(WebSocketDisconnect) as closed, connection:
        pass
    return closed.value.code == 1008


def test_the_log_feed_is_for_administrators(log_socket, normal_user, admin_user, monkeypatch):
    readers = app.state.log_manager.active_connections
    assert refused(log_socket())
    assert refused(log_socket(normal_user))
    assert refused(log_socket(admin_user, origin="https://elsewhere.example"))
    assert not readers

    monkeypatch.setattr(log_feed, "MAX_READERS", 1)
    with log_socket(admin_user, origin="http://testserver"):
        assert len(readers) == 1
        assert refused(log_socket(admin_user))
    assert not readers


def test_the_log_feed_ends_with_the_administrator_role(log_socket, admin_user, db, monkeypatch):
    monkeypatch.setattr(log_feed, "SESSION_CHECK_SECONDS", 0.01)
    with log_socket(admin_user) as feed:
        admin_user["user"].is_superuser = False
        db.commit()
        while (message := feed.receive())["type"] == "websocket.send":
            pass
        assert (message["type"], message["code"]) == ("websocket.close", 1008)
    assert not app.state.log_manager.active_connections
