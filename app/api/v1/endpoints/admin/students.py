"""
Admin — One Student at a Time
What somebody has tried, how much they may ask the AI mentor, who was refused at sign-in, and messages.
"""
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import deps
from app.api.v1.endpoints.admin.shared import add_audit_log, get_current_admin_user
from app.api.v1.endpoints.support import MessageText, Subject
from app.models.user import ChallengeAttempt, FailedSignIn, User
from app.services import sign_in_log
from app.services.ai_mentor_quota_service import get_quota_limit, used_this_week
from app.services.challenge_metadata_service import enabled_labs, local_labs
from app.services.platform_config import MENTOR_LIMITS
from app.services.support import send_notice

logger = logging.getLogger(__name__)
router = APIRouter()

Recipients = Annotated[list[int], Field(min_length=1, max_length=5000)]
NAMED = 20  # in the audit log


class MentorLimit(BaseModel):
    user_ids: Recipients
    limit: int | None = Field(ge=MENTOR_LIMITS[0], le=MENTOR_LIMITS[1], strict=True)


class Message(BaseModel):
    user_ids: Recipients
    subject: Subject
    body: MessageText


def _utc(value) -> str | None:
    return value.isoformat() + "Z" if value else None


def _chosen(db: Session, user_ids: list[int]) -> list[User]:
    users = db.scalars(select(User).where(User.id.in_(user_ids)).order_by(User.username)).all()
    if not users:
        raise HTTPException(404, "User not found")
    return users


def _names(users: list[User]) -> str:
    if len(users) == 1:
        return f"{users[0].username} (ID: {users[0].id})"
    names = ", ".join(user.username for user in users[:NAMED])
    return f"{len(users)} operatives: {names}{f' and {len(users) - NAMED} more' if len(users) > NAMED else ''}"


@router.get("/users/{user_id}")
def get_user(user_id: int, db: Session = Depends(deps.get_db)) -> dict[str, Any]:
    """What the list of accounts leaves out."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    return {
        "id": user.id, "registered_at": _utc(user.created_at),
        "mentor": {"limit": get_quota_limit(user), "own_limit": user.mentor_limit, "used": used_this_week(db, user.id)},
        "failed_sign_ins": sign_in_log.count(db, FailedSignIn.user_id == user.id),
    }


@router.get("/attempts")
def get_attempts(db: Session = Depends(deps.get_db), user_id: Annotated[int | None, Query()] = None,
                 challenge_id: Annotated[str | None, Query(max_length=100)] = None) -> list[dict[str, Any]]:
    """Everything one student has tried, or everybody who has tried one lab. There is one row for each pair."""
    if (user_id is None) == (challenge_id is None):
        raise HTTPException(422, "Name either a user or a lab")
    wanted = ChallengeAttempt.user_id == user_id if challenge_id is None else ChallengeAttempt.challenge_id == challenge_id
    titles = {lab["id"]: lab["title"] for lab in [*local_labs(), *enabled_labs()]}
    rows = db.execute(select(ChallengeAttempt, User.username).join(User, User.id == ChallengeAttempt.user_id)
                      .where(wanted).order_by(ChallengeAttempt.updated_at.desc(), ChallengeAttempt.id.desc()))
    return [{
        "id": attempt.id, "user": username, "challenge_id": attempt.challenge_id, "title": titles.get(attempt.challenge_id),
        "attempts": attempt.attempts_count, "solved": bool(attempt.is_success), "score": attempt.clean_code_score,
        "seconds": attempt.time_to_solve_seconds, "has_code": bool(attempt.last_successful_code),
        "opened_at": _utc(attempt.created_at), "updated_at": _utc(attempt.updated_at),
    } for attempt, username in rows]


@router.get("/attempts/{attempt_id}/code")
def get_accepted_code(attempt_id: int, db: Session = Depends(deps.get_db)) -> dict[str, str]:
    """The last answer that passed the check. Others are not kept."""
    attempt = db.get(ChallengeAttempt, attempt_id)
    if attempt is None or not attempt.last_successful_code:
        raise HTTPException(404, "NO_ACCEPTED_CODE")
    return {"code": attempt.last_successful_code}


@router.get("/failed-sign-ins")
def get_failed_sign_ins(db: Session = Depends(deps.get_db)) -> dict[str, Any]:
    """The newest refusals, and what looks like guessing among those of the last day."""
    return {
        "days": sign_in_log.RETENTION.days,
        "last_day": sign_in_log.count(db, sign_in_log.last_day()),
        "guessing": [{**found, "last": _utc(found["last"])} for found in sign_in_log.guessing(db)],
        "entries": [{
            "id": entry.id, "time": _utc(entry.occurred_at), "user": username, "reason": entry.reason,
            "address": entry.address, "user_agent": entry.user_agent,
        } for entry, username in sign_in_log.newest(db, limit=500)],
    }


@router.put("/mentor-limit")
def set_mentor_limit(data: MentorLimit, db: Session = Depends(deps.get_db),
                     admin: User = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Questions a week for each lab. An empty limit gives the accounts that of the platform again."""
    users = _chosen(db, data.user_ids)
    for user in users:
        user.mentor_limit = data.limit
    names = _names(users)
    db.commit()
    add_audit_log(admin.id, "MENTOR_LIMIT", f"Mentor limit {'default' if data.limit is None else data.limit} for {names}")
    logger.info("Admin %s set the mentor limit of %d users to %s", admin.username, len(users), data.limit)
    return {"status": "success", "affected": len(users)}


@router.post("/messages", status_code=201)
def send_message(data: Message, db: Session = Depends(deps.get_db),
                 admin: User = Depends(get_current_admin_user)) -> dict[str, Any]:
    """Begin a conversation in "Help & Support" with each of them. Whoever is blocked could not read it."""
    users = [user for user in _chosen(db, data.user_ids) if user.is_active]
    if not users:
        raise HTTPException(409, "NOBODY_TO_WRITE_TO")
    send_notice(db, users, data.subject, data.body)
    names = _names(users)
    db.commit()
    add_audit_log(admin.id, "MESSAGE_SEND", f"Message '{data.subject}' to {names}")
    logger.info("Admin %s sent a message to %d users", admin.username, len(users))
    return {"status": "success", "sent": len(users)}
