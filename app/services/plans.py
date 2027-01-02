"""What the free plan opens and what needs Pro. The pages only show it: every endpoint that gives a lab asks here."""
from collections.abc import Iterable
from typing import TYPE_CHECKING

from fastapi import HTTPException

from app.services.challenge_metadata_service import lab_order, local_labs

if TYPE_CHECKING:
    from app.models.user import User

PRO_PRICE = "$10"
PRO_MENTOR_LIMIT = 100
FREE_LABS = 3
# What somebody without access still sees in the list: which lab it is, never its text, code or hint.
_LISTED = {
    "id", "level", "title", "display_title", "target_label", "target_vendor", "target_product", "cve_id", "category",
    "difficulty", "cvss", "cwe", "file_context", "skill", "stage", "standard", "is_live", "year", "month", "track_group",
    "threat_group", "top_rank", "year_rank", "year_limit",
}


def has_pro(user: "User") -> bool:
    return bool(user.is_superuser or user.is_pro)


def free_lab_ids() -> list[str]:
    """The first lab of each AppSec category: none of them waits for another lab to be solved."""
    first: dict[str, str] = {}
    for lab in sorted((lab for lab in local_labs("appsec") if not lab.get("disabled")), key=lab_order):
        first.setdefault(lab["category"], lab["id"])
    return list(first.values())[:FREE_LABS]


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
