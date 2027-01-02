"""What the landing page says about the labs: read from the catalogs, so it stays true when they change."""
from __future__ import annotations

from collections import Counter

from app.api.v1.endpoints.infrasec import live_labs
from app.services.arena_service import DIFFICULTY_REWARDS, ArenaService
from app.services.challenge_metadata_service import local_labs, normalize_difficulty
from app.services.lab_translation import LABS, localized_labs
from app.services.plans import free_lab_ids

TOPICS = {
    "code": "NVD NIST: Application Security",
    "supply": "GitHub Advisory: Supply Chain",
    "kubernetes": "Artifact Hub CNCF: Kubernetes Policy",
}
# One of each topic. The last one is shown while the CISA feed has nothing to show.
EXAMPLES = ("APPSEC_NVD_001", "APPSEC_GHSA_004", "APPSEC_CNCF_002", "APPSEC_GHSA_003")


def _card(lab: dict, **shown) -> dict:
    difficulty = normalize_difficulty(lab.get("difficulty"), lab.get("cvss"))
    return {"difficulty": difficulty, "xp": ArenaService.get_base_reward(difficulty), **shown}


def _appsec_card(lab: dict, language: str, free: list[str]) -> dict:
    copy = lab
    if language == "ka":
        copy = LABS.get(lab["id"]) or localized_labs([lab], language)[0].get("translation_ka") or lab
    return _card(lab, free=lab["id"] in free, track="AppSec", url="/appsec", code=lab.get("cwe"), title=copy["title"], text=copy["task"])


def _kev_card(lab: dict, free: list[str]) -> dict:
    """Its text is the page's own: the record describes a product, not what the student does."""
    product = " · ".join(filter(None, (lab.get("target_vendor"), lab.get("target_product"))))
    return _card(lab, free=lab["id"] in free, track="InfraSec", url="/arena", code=lab["cve_id"], title=product or lab["title"], text=None,
                 year=lab["cve_id"].split("-")[1])


def summary(language: str) -> dict:
    appsec, infra = ([lab for lab in local_labs(track) if not lab.get("disabled")] for track in ("appsec", "infra"))
    live = live_labs()
    topics = Counter(lab.get("category") for lab in appsec)
    by_id = {lab["id"]: lab for lab in appsec}
    free = free_lab_ids()
    examples = [_appsec_card(by_id[name], language, free) for name in EXAMPLES if name in by_id]
    newest = next((lab for lab in live if lab["cve_id"].startswith("CVE-")), None)
    if newest:
        examples = [*examples[:3], _kev_card(newest, free)]
    first = by_id.get(EXAMPLES[0])
    return {
        "appsec": len(appsec),
        "infrasec": len(infra) + len(live),
        "topics": {name: topics[category] for name, category in TOPICS.items()},
        "examples": examples,
        "first": first and {
            "file": first["file_context"].rsplit("/", 1)[-1], "cwe": first["cwe"], "title": examples[0]["title"],
            "lines": [line for line in first["vulnCode"] if line.get("vuln") and not line["t"].lstrip().startswith("#")],
        },
        "rewards": {"low": min(DIFFICULTY_REWARDS.values()), "high": max(DIFFICULTY_REWARDS.values())},
    }
