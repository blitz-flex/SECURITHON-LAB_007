from appsec_fixes import PASSING_FIXES
import pytest
from fastapi import status
from app.crud import user as user_crud
from app.models.user import User

def test_admin_endpoints_by_normal_user_denied(client, normal_user):
    # Try fetching users
    response = client.get("/api/v1/admin/users", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_403_FORBIDDEN
    
    # Try updating settings
    payload = {"maintenance_mode": True}
    response2 = client.post("/api/v1/admin/settings", json=payload, headers=normal_user["headers"])
    assert response2.status_code == status.HTTP_403_FORBIDDEN

def test_admin_endpoints_by_anonymous_user_denied(client):
    response = client.get("/api/v1/admin/users")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_admin_page_by_anonymous_user_redirects_to_login(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code in (status.HTTP_303_SEE_OTHER, status.HTTP_307_TEMPORARY_REDIRECT)
    assert response.headers["location"] == "/login"


def test_admin_page_by_normal_user_denied(client, normal_user):
    response = client.get("/admin", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_admin_page_by_admin_user_allowed(client, admin_user):
    response = client.get("/admin", headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert "Admin" in response.text or "OCC" in response.text

def test_get_all_users_as_admin(client, admin_user, normal_user):
    response = client.get("/api/v1/admin/users", headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert len(data) >= 2
    usernames = [u["username"] for u in data]
    assert admin_user["username"] in usernames
    assert normal_user["username"] in usernames

def test_promote_user_action(client, admin_user, normal_user, db):
    payload = {"action": "promote"}
    url = f"/api/v1/admin/users/{normal_user['user'].id}/action"
    response = client.post(url, json=payload, headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_superuser"] is True
    
    # Verify in DB
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.is_superuser is True


def test_admin_name_reserved(client):
    response = client.post("/api/v1/auth/register", json={
        "username": "Admin", "email": "admin@example.com", "password": "password123",
    })
    assert response.status_code == 400


def test_ban_user_action(client, admin_user, normal_user, db):
    # Initially user is active
    assert normal_user["user"].is_active is True
    
    payload = {"action": "ban"}
    url = f"/api/v1/admin/users/{normal_user['user'].id}/action"
    response = client.post(url, json=payload, headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["is_active"] is False
    
    # Verify in DB
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.is_active is False

def test_prevent_self_deletion(client, admin_user):
    url = f"/api/v1/admin/users/{admin_user['user'].id}"
    response = client.delete(url, headers=admin_user["headers"])
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Cannot delete your own admin account" in response.json()["detail"]

def test_update_platform_settings(client, admin_user):
    payload = {"maintenance_mode": True, "global_announcement": "System update scheduled."}
    response = client.post("/api/v1/admin/settings", json=payload, headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["config"]["maintenance_mode"] is True

    # Revert back
    payload["maintenance_mode"] = False
    response2 = client.post("/api/v1/admin/settings", json=payload, headers=admin_user["headers"])
    assert response2.status_code == status.HTTP_200_OK


def test_db_check_endpoint(client, admin_user):
    """Test System Integrity Scan (/api/v1/admin/db-check) endpoint."""
    response = client.post("/api/v1/admin/db-check", headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "success"
    assert "Integrity Check Passed" in data["message"]
    assert "records verified" in data["message"]


def test_system_backup_endpoint(client, admin_user, tmp_path, monkeypatch):
    """Test Secure DB Snapshot (/api/v1/admin/system/backup) endpoint."""
    from app.api.v1.endpoints.admin import system

    monkeypatch.setattr(system, "BACKUPS_DIR", tmp_path)
    monkeypatch.delenv("S3_BACKUP_BUCKET", raising=False)
    response = client.post("/api/v1/admin/system/backup", headers=admin_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "success"
    assert "SEC_LAB_SNAP_" in data["filename"]
    assert "Backup snapshot archived:" in data["message"]
    assert (tmp_path / data["filename"]).is_file()


def test_catalog_updates_are_shared_and_do_not_overwrite_other_track(client, admin_user, tmp_path, monkeypatch):
    from app.services import challenge_metadata_service as catalog
    from app.api.v1.endpoints.appsec import load_appsec_curriculum

    for key, path in list(catalog.CATALOGS.items()):
        copy = tmp_path / path.name
        copy.write_bytes(path.read_bytes())
        monkeypatch.setitem(catalog.CATALOGS, key, copy)

    headers = admin_user["headers"]
    url = "/api/v1/admin/curriculum"
    assert len(client.get(url, headers=headers).json()) == 24
    assert client.post(url, headers=headers, json={"id": "missing-editor"}).status_code == 422
    custom = dict(id="ID_22", category="Identity", title="Example", cwe="CWE-798", cvss=5,
                  description="Example", task="Use environment variables", skill="defense",
                  file_context="settings.js", starter="const secret = 'HARDCODED_SECRET_VALUE';")
    assert client.post(url, headers=headers, json=custom).status_code == 200
    assert catalog.find_lab("ID_22")["file_context"] == "settings.js"
    cid = "APPSEC_NVD_001"
    toggle = f"{url}/{cid}/toggle"
    assert client.post(toggle, headers=headers, json={"enabled": False}).status_code == 200
    assert catalog.find_lab(cid) is None and len(load_appsec_curriculum()) == 23
    assert catalog.find_lab("ID_22")
    assert client.post(toggle, headers=headers, json={"enabled": True}).status_code == 200
    assert catalog.find_lab(cid) and len(load_appsec_curriculum()) == 24


def test_lab_edits_follow_a_link_out_of_the_package(tmp_path):
    """The container keeps the catalogs outside the package, where its user may not write."""
    from app.api.v1.endpoints.admin.curriculum import _save

    kept, link = tmp_path / "catalogs" / "labs.json", tmp_path / "package" / "labs.json"
    for path in (kept, link):
        path.parent.mkdir()
    link.symlink_to(kept)
    _save(link, [{"id": "ID_22"}])
    assert link.is_symlink() and "ID_22" in kept.read_text()
    assert list(link.parent.iterdir()) == [link]


def test_admin_measures_submissions_not_opens(client, admin_user, normal_user):
    url = "/api/v1/admin/intelligence"
    cid = "APPSEC_NVD_001"
    client.post("/api/v1/arena/open", headers=normal_user["headers"], json={"challenge_id": cid})
    assert client.get(url, headers=admin_user["headers"]).json()["summary"]["total_events"] == 0
    for code in ["invalid", PASSING_FIXES["APPSEC_NVD_001"]]:
        client.post("/api/v1/arena/verify", headers=normal_user["headers"], json={"challenge_id": cid, "code": code})
    measured = client.get(url, headers=admin_user["headers"]).json()
    assert measured["summary"]["total_events"] == 2
    assert measured["summary"]["total_solved"] == 1
    assert measured["friction"][0]["friction_score"] == 50
    assert measured["replays"] == []
    stats = client.get("/api/v1/admin/analytics", headers=admin_user["headers"]).json()
    assert stats["stats"]["active_labs"] == 0


def test_session_kick_revokes_token_without_banning(client, normal_user, admin_user):
    user = normal_user["user"]
    response = client.post(f"/api/v1/admin/sessions/{user.id}/kick", headers=admin_user["headers"])
    assert response.status_code == 200 and user.is_active
    assert client.get("/api/v1/users/me", headers=normal_user["headers"]).status_code == 401


@pytest.mark.parametrize("command", ["ban", "kick"])
def test_shell_ban_and_kick_end_old_sessions(client, normal_user, admin_user, monkeypatch, command):
    labs_removed = []
    monkeypatch.setattr("app.core.sandbox.sandbox_manager.remove_user_labs", labs_removed.append)
    # The audit writer opens its own connection, which only waits on the test's open transaction.
    monkeypatch.setattr("app.api.v1.endpoints.admin.shared.add_audit_log", lambda *args: None)
    for line in (f"{command} {normal_user['username']}", f"unban {normal_user['username']}"):
        response = client.post("/api/v1/system/shell", headers=admin_user["headers"], json={"command": line})
        assert "HAS BEEN" in response.json()["output"]
    assert normal_user["user"].is_active
    assert client.get("/api/v1/users/me", headers=normal_user["headers"]).status_code == 401
    assert labs_removed == [normal_user["user"].id]
