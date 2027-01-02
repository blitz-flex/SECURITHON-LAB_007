"""
AppSec Fortress Endpoint
Serves the live-enriched application security curriculum.
Fetches real-world CVEs, GHSA advisories, and CNCF policies dynamically.
"""
import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import ReportLanguage, get_current_user
from app.models.user import User
from app.services.challenge_metadata_service import local_labs
from app.services.lab_translation import localized_labs
from app.services.plans import labs_for
from app.services.appsec_intel_service import (
    fetch_artifact_hub_policies,
    fetch_github_advisory,
    fetch_nvd_cwe_intel,
)

logger = logging.getLogger(__name__)
router = APIRouter()

def load_appsec_curriculum() -> list[dict]:
    return [lab for lab in local_labs("appsec") if not lab.get("disabled")]


async def _enrich_lab(lab: dict[str, Any]) -> dict[str, Any]:
    """Dynamically enrich a lab item with live external threat intelligence without distorting lab identity."""
    enriched = dict(lab)
    stage = lab.get("stage")
    query = lab.get("intel_query", {})

    # Ensure authentic lab identity and cve_id are preserved
    enriched["cve_id"] = lab.get("cve_id") or lab.get("cwe") or lab.get("id")
    enriched["display_title"] = lab.get("title")
    enriched["target_label"] = lab.get("title")
    enriched["situation_report"] = lab.get("briefing") or lab.get("task")

    try:
        if stage == "commit" and "nvd_cwe" in query:
            intel = await fetch_nvd_cwe_intel(query["nvd_cwe"])
            if intel:
                top = intel[0]
                enriched["external_advisory"] = top.get("description") or top.get("summary")

        elif stage == "build" and "github_package" in query:
            eco = query.get("github_ecosystem", "npm")
            pkg = query.get("github_package")
            intel = await fetch_github_advisory(eco, pkg)
            if intel:
                top = intel[0]
                enriched["external_advisory"] = top.get("summary")

        elif stage == "cluster" and "k8s_cwe" in query:
            intel = await fetch_artifact_hub_policies(query["k8s_cwe"])
            if intel:
                top = intel[0]
                enriched["external_advisory"] = top.get("description")

    except Exception as exc:
        logger.warning("Failed to dynamically enrich lab %s: %s", lab.get("id"), exc or type(exc).__name__)

    return enriched


@router.get("/curriculum")
async def get_appsec_curriculum(language: ReportLanguage = "en", user: User = Depends(get_current_user)) -> list[dict]:
    """Return the live-enriched AppSec Fortress lab catalog, as far as the plan of the account opens it."""
    base_labs = load_appsec_curriculum()
    enriched_labs = await asyncio.gather(*[_enrich_lab(lab) for lab in base_labs])
    return labs_for(user, localized_labs(enriched_labs, language))
