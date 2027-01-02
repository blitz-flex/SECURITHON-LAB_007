"""
Admin — User Management
Endpoints for listing, modifying, and deleting user accounts.
"""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app.api import deps
from app.crud import user as users_crud
from app.models.user import User, ChallengeAttempt, AIMentorQuota
from app.core.sandbox import sandbox_manager
from app.api.v1.endpoints.admin.shared import get_current_admin_user, add_audit_log

logger = logging.getLogger(__name__)

router = APIRouter()
PLANS = {"grant_pro": True, "revoke_pro": False}


# ── Schemas ───────────────────────────────────────────────────────────────────

class UserResponse(schemas.user.User):
    id: int
    is_active: bool
    is_superuser: bool
    is_pro: bool
    has_avatar: bool = False
    last_active: Any = None
    last_ip: Any = None
    user_agent: Any = None


class ActionRequest(BaseModel):
    action: str


class BulkActionRequest(BaseModel):
    user_ids: list[int]
    action: str
    message: str | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_user_or_404(db: Session, user_id: int) -> User:
    """Fetch a user by ID or raise 404."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@contextmanager
def _keeping_an_administrator(db: Session) -> Iterator[None]:
    """Take back the change made inside when nobody could administer the platform after it."""
    administrators = select(User.id).where(User.is_superuser.is_(True), User.is_active.is_(True)).with_for_update()
    # Two administrators removing each other must take turns: PostgreSQL waits here, SQLite at the flush.
    db.scalars(administrators).all()
    yield
    db.flush()
    if db.scalars(administrators).first() is None:
        db.rollback()
        raise HTTPException(409, "LAST_ADMIN")


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=list[UserResponse])
def get_users(db: Session = Depends(deps.get_db)) -> list[UserResponse]:
    """Return all registered users."""
    users = db.query(User).all()
    logger.debug("Admin fetched user list (%d users)", len(users))
    return users


@router.post("/users/bulk-action")
def bulk_user_action(
    req: BulkActionRequest,
    db: Session = Depends(deps.get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Apply a bulk action (deactivate, activate, grant_pro, revoke_pro, reset_xp, reset_password, broadcast) to multiple users."""
    if not req.user_ids:
        raise HTTPException(status_code=400, detail="No users selected")

    users = db.query(User).filter(User.id.in_(req.user_ids)).all()
    affected_count = 0
    signed_out: list[int] = []

    if req.action == "deactivate":
        with _keeping_an_administrator(db):
            for u in users:
                if u.id != current_admin.id:
                    u.session_version += 1
                    u.is_active = False
                    signed_out.append(u.id)
        affected_count = len(signed_out)
    elif req.action == "activate":
        for u in users:
            u.is_active = True
            affected_count += 1
    elif req.action in PLANS:
        for u in users:
            u.is_pro = PLANS[req.action]
            affected_count += 1
    elif req.action == "reset_xp":
        for u in users:
            u.points = 0
            u.solved_labs = "[]"
            u.leaderboard_efficiency_total = 0
            u.leaderboard_efficiency_count = 0
            u.leaderboard_clean_code_total = 0
            u.leaderboard_clean_code_count = 0
            u.leaderboard_current_rank = None
            u.leaderboard_previous_rank = None
            
            # Wipe saved codes and attempt telemetry
            db.query(ChallengeAttempt).filter(ChallengeAttempt.user_id == u.id).delete(synchronize_session=False)
            
            affected_count += 1
    elif req.action == "reset_password":
        from app.core.email import issue_code
        for u in users:
            if issue_code(db, u, "reset"):
                affected_count += 1
        if not affected_count:
            raise HTTPException(503, "No reset codes could be delivered")
    elif req.action == "broadcast":
        # Log notification / message broadcast
        affected_count = len(users)
    else:
        raise HTTPException(status_code=400, detail=f"Invalid bulk action '{req.action}'")

    users_crud.update_ranks(db)
    db.commit()
    for user_id in signed_out:
        sandbox_manager.remove_user_labs(user_id)
    msg = f"Bulk action '{req.action}' applied to {affected_count} operatives."
    add_audit_log(current_admin.id, "BULK_USER_ACTION", msg)
    logger.info("Admin %s executed bulk action %s on %d users", current_admin.username, req.action, affected_count)

    return {"status": "success", "affected": affected_count, "action": req.action}


@router.post("/users/{user_id}/action")
def user_action(
    user_id: int,
    action_req: ActionRequest,
    db: Session = Depends(deps.get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Apply a moderation action (promote / demote / grant_pro / revoke_pro / reset_xp / ban) to a user."""
    user = _get_user_or_404(db, user_id)
    action = action_req.action

    def _reset_xp(u: User) -> None:
        u.points = 0
        u.solved_labs = "[]"
        u.leaderboard_efficiency_total = 0
        u.leaderboard_efficiency_count = 0
        u.leaderboard_clean_code_total = 0
        u.leaderboard_clean_code_count = 0
        u.leaderboard_current_rank = None
        u.leaderboard_previous_rank = None
        
        # Wipe saved codes and attempt telemetry
        db.query(ChallengeAttempt).filter(ChallengeAttempt.user_id == u.id).delete(synchronize_session=False)

    action_map = {
        "promote":   lambda u: setattr(u, "is_superuser", True),
        "demote":    lambda u: setattr(u, "is_superuser", False),
        "grant_pro":  lambda u: setattr(u, "is_pro", PLANS["grant_pro"]),
        "revoke_pro": lambda u: setattr(u, "is_pro", PLANS["revoke_pro"]),
        "reset_xp":  _reset_xp,
        "ban":       lambda u: setattr(u, "is_active", not u.is_active),
    }

    if action not in action_map:
        raise HTTPException(status_code=400, detail=f"Invalid action '{action}'")

    signs_out = action in {"ban", "promote", "demote"}
    with _keeping_an_administrator(db):
        action_map[action](user)
        if signs_out:
            user.session_version += 1
    users_crud.update_ranks(db)
    db.commit()
    if signs_out:
        sandbox_manager.remove_user_labs(user.id)
    db.refresh(user)

    add_audit_log(current_admin.id, f"USER_{action.upper()}", f"Applied '{action}' to {user.username} (ID: {user_id})")
    logger.info("Admin %s applied '%s' to user %s", current_admin.username, action, user.username)

    return {
        "status": "success",
        "user_id": user.id,
        "action": action,
        "is_active": user.is_active,
        "points": user.points,
        "is_superuser": user.is_superuser,
        "is_pro": user.is_pro,
    }


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(deps.get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, str]:
    """Permanently delete a user account."""
    user = _get_user_or_404(db, user_id)

    if user.id == current_admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")

    username = user.username
    with _keeping_an_administrator(db):
        for model in (AIMentorQuota, ChallengeAttempt):
            db.query(model).filter_by(user_id=user_id).delete(synchronize_session=False)
        db.delete(user)
    users_crud.update_ranks(db)
    db.commit()
    sandbox_manager.remove_user_labs(user_id)

    add_audit_log(current_admin.id, "USER_DELETE", f"Operative {username} (ID: {user_id}) permanently removed.")
    logger.info("Admin %s deleted user %s (ID: %d)", current_admin.username, username, user_id)

    return {"status": "success", "message": "User deleted successfully"}

