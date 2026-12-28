"""
Tests for AppSec Fortress External Threat Intelligence endpoints.
Verifies proxy routing, input validation, and fail-closed security guarantees.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_intel_cwe_endpoint_valid():
    response = client.get("/api/v1/appsec/intel/cwe/CWE-89")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)


def test_intel_cwe_endpoint_invalid_format():
    response = client.get("/api/v1/appsec/intel/cwe/INVALID-CWE-123456")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid CWE ID format."


def test_intel_supply_endpoint_valid():
    response = client.get("/api/v1/appsec/intel/supply/npm/lodash")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)


def test_intel_supply_endpoint_invalid_ecosystem():
    response = client.get("/api/v1/appsec/intel/supply/unsupported_eco/package")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid ecosystem."


def test_intel_k8s_endpoint_valid():
    response = client.get("/api/v1/appsec/intel/k8s/CWE-250")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)


def test_intel_k8s_endpoint_invalid():
    response = client.get("/api/v1/appsec/intel/k8s/bad_cwe")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid CWE ID format."
