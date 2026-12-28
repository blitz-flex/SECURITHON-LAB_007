"""
AppSec Fortress — Intel Proxy Endpoints
Serves contextual threat intelligence from NVD, GitHub Advisory, and Artifact Hub.
All responses are fail-closed: empty arrays on API failure.
"""
from fastapi import APIRouter, HTTPException

from app.services.appsec_intel_service import (
    fetch_artifact_hub_policies,
    fetch_github_advisory,
    fetch_nvd_cwe_intel,
)
from app.services.challenge_metadata_service import local_labs

router = APIRouter()


def _require_lab_reference(**query: str) -> None:
    """Any other question would let one account use up the quotas that everyone's answers depend on."""
    if not any(query.items() <= lab.get("intel_query", {}).items() for lab in local_labs("appsec")):
        raise HTTPException(404, "No lab refers to this.")


@router.get("/cwe/{cwe_id}")
async def get_cwe_intel(cwe_id: str) -> list[dict]:
    """Return real-world CVE context for a CWE from NVD NIST."""
    _require_lab_reference(nvd_cwe=cwe_id)
    return await fetch_nvd_cwe_intel(cwe_id)


@router.get("/supply/{ecosystem}/{package}")
async def get_supply_intel(ecosystem: str, package: str) -> list[dict]:
    """Return GitHub Security Advisories for a package."""
    _require_lab_reference(github_ecosystem=ecosystem, github_package=package)
    return await fetch_github_advisory(ecosystem, package)


@router.get("/k8s/{cwe_id}")
async def get_k8s_policy_intel(cwe_id: str) -> list[dict]:
    """Return CNCF/Artifact Hub Kubernetes security policies for a CWE."""
    _require_lab_reference(k8s_cwe=cwe_id)
    return await fetch_artifact_hub_policies(cwe_id)
