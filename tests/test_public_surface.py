"""What a visitor without an account can reach."""
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app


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
