"""
Server-authoritative challenge metadata lookup.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any


_DIR = Path(__file__).resolve().parents[1] / "api/v1/endpoints"
CATALOGS = {"infra": _DIR / "curriculum.json", "appsec": _DIR / "appsec_curriculum.json"}


@dataclass(frozen=True)
class ChallengeMetadata:
    id: str
    difficulty: str
    category: str = ""
    cwe: str = ""
    cvss: float | None = None
    source: str = "fallback"


_DIFFICULTY_ALIASES = {
    "low": "easy",
    "beginner": "easy",
    "intermediate": "medium",
    "high": "hard",
    "expert": "critical",
    "extreme": "critical",
}


def normalize_difficulty(value: Any, cvss: Any = None) -> str:
    key = str(value or "").strip().lower()
    if not key:
        try:
            score = float(cvss or 0)
        except (TypeError, ValueError):
            score = 0
        if score >= 9:
            key = "critical"
        elif score >= 7:
            key = "hard"
        elif score >= 4:
            key = "medium"
        else:
            key = "easy"

    key = _DIFFICULTY_ALIASES.get(key, key)
    return key if key in {"easy", "medium", "hard", "critical"} else "medium"


@lru_cache(maxsize=2)
def _read_catalog(path: Path, modified: int) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def local_labs(track: str | None = None) -> list[dict]:
    paths = [CATALOGS[track]] if track else CATALOGS.values()
    return [lab for path in paths for lab in _read_catalog(path, path.stat().st_mtime_ns)]


def enabled_labs() -> list[dict]:
    from app.api.v1.endpoints.infrasec import live_labs
    return [lab for lab in local_labs() if not lab.get("disabled")] + live_labs()


def find_lab(challenge_id: str) -> dict | None:
    return next((lab for lab in enabled_labs() if lab["id"] == challenge_id), None)


def prerequisite(challenge_id: str) -> str | None:
    """Match Arena's difficulty-first order within a category, month or year."""
    def group(lab):
        if lab.get("is_live"):
            return lab.get("month") if lab.get("year") == 2026 and lab.get("month") else lab["year"]
        return lab["category"]

    def order(lab):
        tier = normalize_difficulty(lab.get("difficulty"), lab.get("cvss"))
        return ("easy", "medium", "hard", "critical").index(tier), lab.get("year_rank") or lab["level"]

    lab = find_lab(challenge_id)
    if not lab:
        return None
    previous = max((x for x in enabled_labs() if group(x) == group(lab) and order(x) < order(lab)),
                   key=order, default=None)
    return previous["id"] if previous else None


def _from_curriculum(challenge_id: str) -> ChallengeMetadata | None:
    lab = find_lab(challenge_id)
    if not lab:
        return None
    cvss = lab.get("cvss")
    try:
        cvss_value = float(cvss) if cvss is not None else None
    except (TypeError, ValueError):
        cvss_value = None
    return ChallengeMetadata(
        id=challenge_id,
        difficulty=normalize_difficulty(lab.get("difficulty"), cvss_value),
        category=str(lab.get("category") or ""),
        cwe=str(lab.get("cwe") or ""),
        cvss=cvss_value,
        source="curriculum",
    )


def _legacy_fallback(challenge_id: str) -> ChallengeMetadata | None:
    legacy_exact = {
        "cwe89": ("medium", "Web Security", "CWE-89", 7.9),
        "cwe79": ("medium", "Web Security", "CWE-79", 6.1),
        "cwe287": ("medium", "Identity & Access", "CWE-287", 6.5),
        "sqli_basic": ("medium", "Web Security", "CWE-89", 7.5),
        "cmdi_basic": ("critical", "Infrastructure", "CWE-78", 9.8),
        "xss_stored": ("medium", "Web Security", "CWE-79", 6.1),
        "auth_bypass": ("hard", "Identity & Access", "CWE-287", 8.1),
    }
    if challenge_id in legacy_exact:
        difficulty, category, cwe, cvss = legacy_exact[challenge_id]
        return ChallengeMetadata(challenge_id, difficulty, category, cwe, cvss, "legacy")

    legacy_patterns = [
        (r"^ID_[01]$", "medium", "Identity & Secrets"),
        (r"^IAC_1$", "medium", "Infrastructure as Code"),
        (r"^NET_1$", "medium", "Network Security"),
        (r"^CONT_1$", "medium", "Container Security"),
        (r"^K8S_1$", "hard", "Kubernetes Security"),
        (r"^ARCH_1$", "hard", "Cloud Architecture"),
        (r"^SLS_1$", "hard", "Serverless Security"),
        (r"^CICD_1$", "hard", "CI/CD Security"),
        (r"^LIVE_[0-2]$", "critical", "Global Threat Feed"),
    ]
    for pattern, difficulty, category in legacy_patterns:
        if re.fullmatch(pattern, challenge_id):
            return ChallengeMetadata(challenge_id, difficulty, category, source="legacy")
    return None


def get_challenge_metadata(challenge_id: str) -> ChallengeMetadata | None:
    if any(lab["id"] == challenge_id and lab.get("disabled") for lab in local_labs()):
        return None
    return _from_curriculum(challenge_id) or _legacy_fallback(challenge_id)
