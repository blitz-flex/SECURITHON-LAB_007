"""
Admin — Session Management
Endpoints for viewing active sessions and kicking users.
"""
import logging
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import utc_now
from app.api import deps
from app.models.user import User
from app.core.sandbox import sandbox_manager
from app.api.v1.endpoints.admin.shared import get_current_admin_user, add_audit_log

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/sessions")
def get_sessions(db: Session = Depends(deps.get_db)) -> list[dict[str, Any]]:
    """Return users who were active in the last 30 minutes."""
    cutoff = utc_now() - timedelta(minutes=30)
    users = db.query(User).filter(User.last_active >= cutoff).all()

    five_mins_ago = utc_now() - timedelta(minutes=5)
    return [
        {
            "id": u.id,
            "username": u.username,
            "has_avatar": u.has_avatar,
            "ip": u.last_ip or "0.0.0.0",
            "activity": "Active in Dashboard" if u.last_active > five_mins_ago else "Idle",
            "last_active": u.last_active.strftime("%H:%M:%S"),
        }
        for u in users
    ]


@router.post("/sessions/{user_id}/kick")
def kick_session(
    user_id: int,
    db: Session = Depends(deps.get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, str]:
    """Revoke sessions while allowing the user to sign in again."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == current_admin.id:
        raise HTTPException(400, "Use sign out to end your own session")
    user.session_version += 1
    user.last_active = None
    db.commit()
    sandbox_manager.remove_user_labs(user_id)

    add_audit_log(current_admin.id, "SESSION_KICK", f"User {user.username} (ID: {user_id}) signed out.")
    logger.info("Admin %s kicked user %s (ID: %d)", current_admin.username, user.username, user_id)

    return {"status": "success", "message": f"User {user.username} has been signed out."}


@router.post("/sessions/kick-all")
def kick_all_sessions(
    db: Session = Depends(deps.get_db),
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, str]:
    """Revoke sessions for everyone except the current admin."""
    users = db.query(User).filter(User.id != current_admin.id).all()
    ids = [user.id for user in users]
    for user in users:
        user.session_version += 1
        user.last_active = None
    db.commit()
    for user_id in ids:
        sandbox_manager.remove_user_labs(user_id)

    add_audit_log(current_admin.id, "MASS_SESSION_KICK", f"Emergency protocol: {len(users)} operatives disconnected.")
    logger.warning("Admin %s executed mass session kick (%d users)", current_admin.username, len(users))

    return {"status": "success", "message": f"Successfully terminated {len(users)} sessions."}
