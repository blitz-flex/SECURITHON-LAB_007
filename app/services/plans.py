"""What the free plan opens and what needs Pro. The pages only show it: every endpoint that gives a lab asks here."""
from collections.abc import Iterable
from typing import TYPE_CHECKING

from fastapi import HTTPException

from app.services.challenge_metadata_service import lab_group, lab_order, local_labs, normalize_difficulty

if TYPE_CHECKING:
    from app.models.user import User

PRO_PRICE = "$4.99"
PRO_FULL_PRICE = "$10"  # shown crossed out beside the promotion; None ends it
PRO_MENTOR_LIMIT = 100
FREE_LABS = {"appsec": 3, "infrasec": 2}
# What somebody without access still sees in the list: which lab it is, never its text, code or hint.
_LISTED = {
    "id", "level", "title", "display_title", "target_label", "target_vendor", "target_product", "cve_id", "category",
    "difficulty", "cvss", "cwe", "file_context", "skill", "stage", "standard", "is_live", "year", "month", "track_group",
    "threat_group", "top_rank", "year_rank", "year_limit",
}


def has_pro(user: "User") -> bool:
    return bool(user.is_superuser or user.is_pro)


def _first_of_each_group(labs: Iterable[dict]) -> list[dict]:
    """None of them waits for another lab to be solved."""
    first: dict[str | int, dict] = {}
    for lab in sorted(labs, key=lab_order):
        first.setdefault(lab_group(lab), lab)
    return list(first.values())


def _free_appsec() -> list[str]:
    labs = _first_of_each_group(lab for lab in local_labs("appsec") if not lab.get("disabled"))
    return [lab["id"] for lab in labs][:FREE_LABS["appsec"]]


def _free_infrasec() -> list[str]:
    """Easy labs with different code. The oldest groups come first: the feed adds to the newest month, so these rarely change."""
    from app.api.v1.endpoints.infrasec import live_labs
    chosen: dict[str, str] = {}
    for lab in sorted(_first_of_each_group(live_labs()), key=lambda lab: str(lab_group(lab))):
        if normalize_difficulty(lab.get("difficulty"), lab.get("cvss")) == "easy":
            chosen.setdefault(lab["file_context"], lab["id"])
    return list(chosen.values())[:FREE_LABS["infrasec"]]


def free_lab_ids() -> list[str]:
    return _free_appsec() + _free_infrasec()


def require_pro(user: "User") -> None:
    if not has_pro(user):
        raise HTTPException(403, "PRO_REQUIRED")


def lab_is_open(user: "User", challenge_id: str) -> bool:
    return has_pro(user) or challenge_id in free_lab_ids()


def require_lab(user: "User", challenge_id: str) -> None:
    if not lab_is_open(user, challenge_id):
        raise HTTPException(403, "PRO_REQUIRED")


def labs_for(user: "User", labs: Iterable[dict]) -> list[dict]:
    """The catalog as this account may read it."""
    if has_pro(user):
        return list(labs)
    free = free_lab_ids()
    return [lab if lab["id"] in free else {**{key: lab[key] for key in lab.keys() & _LISTED}, "requires_pro": True} for lab in labs]
