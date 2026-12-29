import pytest
from sqlalchemy.orm import sessionmaker

from app.core.sandbox import SandboxManager
from app.services import platform_config
from app.services.platform_config import PLATFORM_CONFIG

SETTINGS = "/api/v1/admin/settings"


@pytest.fixture(autouse=True)
def restore_config():
    original = dict(PLATFORM_CONFIG)
    yield
    PLATFORM_CONFIG.update(original)


def _register(client):
    return client.post("/api/v1/auth/register", json={
        "username": "newcomer", "email": "newcomer@example.com", "password": "password123"})


def test_registration_can_be_closed(client, admin_user):
    assert client.post(SETTINGS, headers=admin_user["headers"], json={"allow_registration": False}).status_code == 200
    response = _register(client)
    assert response.status_code == 403
    assert response.json()["detail"] == "REGISTRATION_DISABLED"


def test_settings_survive_a_restart(client, admin_user, db):
    client.post(SETTINGS, headers=admin_user["headers"], json={"max_login_attempts": 3, "global_announcement": "hi"})
    PLATFORM_CONFIG.update(max_login_attempts=5, global_announcement="")
    platform_config.load(db)
    assert PLATFORM_CONFIG["max_login_attempts"] == 3
    assert PLATFORM_CONFIG["global_announcement"] == "hi"


@pytest.mark.parametrize("change", [
    {"max_login_attempts": 0}, {"max_login_attempts": "5"}, {"max_login_attempts": None},
    {"allow_registration": "no"}, {"unknown": 1},
])
def test_invalid_settings_are_rejected(client, admin_user, change):
    before = dict(PLATFORM_CONFIG)
    assert client.post(SETTINGS, headers=admin_user["headers"], json=change).status_code == 400
    assert PLATFORM_CONFIG == before


def test_admin_can_sign_in_during_maintenance(client, admin_user):
    PLATFORM_CONFIG["maintenance_mode"] = True
    assert client.get("/dashboard").status_code == 503
    assert client.post("/api/v1/auth/register", json={}).status_code == 503
    assert client.get("/login").status_code == 200
    response = client.post("/api/v1/auth/login/access-token", data={
        "username": admin_user["username"], "password": admin_user["password"]})
    assert response.status_code == 200


def test_audit_view_reads_the_database(client, admin_user, db, monkeypatch):
    # The test keeps one open transaction, so audit writes have to share its connection.
    monkeypatch.setattr("app.api.v1.endpoints.admin.shared.SessionLocal", sessionmaker(bind=db.connection()))
    client.post(SETTINGS, headers=admin_user["headers"], json={"threat_level": "HIGH"})
    entries = client.get("/api/v1/admin/audit-logs", headers=admin_user["headers"]).json()
    assert entries[0]["action"] == "SETTINGS_UPDATE"
    cleared = client.post("/api/v1/system/shell", headers=admin_user["headers"], json={"command": "clearaudit"})
    assert "UNKNOWN_CMD" in cleared.json()["output"]


def test_orphaned_lab_resources_are_removed(monkeypatch):
    removed = []

    class Resource:
        def __init__(self, name):
            self.name = name

        def remove(self, **options):
            removed.append(self.name)

    class Collection:
        def __init__(self, name):
            self.name = name

        def list(self, **options):
            assert options["filters"] == {"label": "seclab-managed"}
            return [Resource(self.name)]

    class Client:
        containers = Collection("container")
        networks = Collection("network")

    def instance(daemon):
        monkeypatch.setenv("DOCKER_HOST", daemon)
        manager = SandboxManager()
        monkeypatch.setattr(manager, "_get_client", lambda: Client())
        manager.reap_orphans()
        return manager

    first = instance("tcp://labs.invalid:1")
    assert removed == ["container", "network"]

    # While the first one runs, what a second one sees on that daemon is in use.
    removed.clear()
    second = instance("tcp://labs.invalid:1")
    assert removed == []

    # A different daemon is nobody else's business.
    elsewhere = instance("tcp://labs.invalid:2")
    assert removed == ["container", "network"]

    # The second still runs after the first has stopped, so a third leaves its labs alone too.
    removed.clear()
    first.release_daemon()
    third = instance("tcp://labs.invalid:1")
    assert removed == []

    # Once every user of the daemon has gone, whatever is left there is orphaned again.
    second.release_daemon()
    third.release_daemon()
    last = instance("tcp://labs.invalid:1")
    assert removed == ["container", "network"]
    last.release_daemon()
    elsewhere.release_daemon()
