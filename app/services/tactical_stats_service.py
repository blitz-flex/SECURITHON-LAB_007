"""
Compute dashboard Tactical Status metrics from user profile + lab progress.
"""
from __future__ import annotations

import json
from typing import Any

from app.services.arena_service import ArenaService
from app.services.challenge_metadata_service import enabled_labs, local_labs

_PILLARS = ("exploitation", "defense", "analysis", "cloud_security")


def parse_solved_labs(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(x) for x in data if x]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


def merge_solved_labs(existing: str | None, extra_ids: list[str]) -> list[str]:
    merged = set(parse_solved_labs(existing))
    merged.update(i for i in extra_ids if i)
    return sorted(merged)


def leaderboard_lab_ids() -> set[str]:
    return {lab["id"] for lab in enabled_labs()}


def solved_valid_count(user: Any, lab_ids: set[str]) -> int:
    """Count solves that still map to enabled curriculum labs."""
    solved = set(parse_solved_labs(getattr(user, "solved_labs", None)))
    return len(solved & lab_ids)


def estimate_points_from_solved_labs(raw: str | None) -> int:
    """Return the minimum persisted XP implied by solved lab ids.

    Speed bonuses are intentionally not reconstructed here; this is a conservative
    repair path for accounts affected by stale point overwrites.
    """
    solved = set(parse_solved_labs(raw))
    if not solved:
        return 0

    labs = enabled_labs()
    difficulty_by_id = {
        str(lab.get("id")): str(lab.get("difficulty") or "medium").lower()
        for lab in labs
        if lab.get("id")
    }

    total = 0
    for lab_id in solved:
        difficulty = difficulty_by_id.get(lab_id)
        if difficulty is None:
            continue
        total += ArenaService.get_base_reward(difficulty)
    return total


def compute_tactical_stats(user: Any) -> dict[str, Any]:
    solved = set(parse_solved_labs(user.solved_labs))
    labs = enabled_labs()
    active = {lab["id"] for lab in labs}
    count = len(solved & active)
    appsec_ids = active & {lab["id"] for lab in local_labs("appsec")}
    started = solved | {attempt.challenge_id for attempt in user.challenge_attempts}
    track_progress = {
        track: {"solved": len(solved & ids), "total": len(ids), "started": bool(started & ids)}
        for track, ids in (("appsec", appsec_ids), ("infra", active - appsec_ids))
    }
    skills = {}
    for pillar in _PILLARS:
        ids = {lab["id"] for lab in labs if lab.get("skill") == pillar}
        skills[pillar] = round(100 * len(ids & solved) / len(ids)) if ids else None

    samples = user.leaderboard_clean_code_count or 0
    skills["clean_code"] = round((user.leaderboard_clean_code_total or 0) / samples) if samples else None
    mfa = bool(user.is_mfa_enabled or getattr(user, "authenticator", None))
    node = max(1, round(80 * count / len(active))) + 20 * mfa if count else 0
    state = "HARDENED" if node >= 80 and mfa else "ACTIVE" if count else "STANDBY"
    return {
        "security_node": node,
        "security_node_label": f"{state} · {count}/{len(active)} labs",
        "skills": skills,
        "labs_solved": count,
        "labs_total": len(active),
        "track_progress": track_progress,
        "mfa_active": mfa,
        "metric_sources": {
            **{p: "completed_labs_by_skill" for p in _PILLARS},
            "clean_code": "measured_static_patch_quality" if samples else "not_enough_data",
        },
        "points": user.points or 0,
    }
