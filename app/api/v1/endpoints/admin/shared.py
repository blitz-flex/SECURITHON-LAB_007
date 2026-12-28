"""
Shared Admin Utilities
Dependency, audit log helper, and shared state used across all admin modules.
"""
import logging
from datetime import datetime
from typing import Any

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
from app.api import deps
from app.db.session import SessionLocal
from app.models.user import User
from app.services.account_security import require_admin
from app.services.platform_config import PLATFORM_CONFIG  # noqa: F401 - re-exported

logger = logging.getLogger(__name__)

# ── Shared state ──────────────────────────────────────────────────────────────

INFRA_NODES: list[dict] = [
    {"id": "node-01", "name": "AUTH_GATEWAY",    "type": "shield",   "region": "EU-WEST",    "uptime": "99.9%", "latency": "14ms",  "status": "UP", "load": 12},
    {"id": "node-02", "name": "LAB_ORCHESTRATOR","type": "server",   "region": "EU-CENTRAL", "uptime": "98.5%", "latency": "42ms",  "status": "UP", "load": 45},
    {"id": "node-03", "name": "DATA_VAULT",      "type": "database", "region": "EU-WEST",    "uptime": "100%",  "latency": "8ms",   "status": "UP", "load": 8},
    {"id": "node-04", "name": "SANDBOX_CLUSTER", "type": "cloud",    "region": "US-EAST",    "uptime": "99.2%", "latency": "115ms", "status": "UP", "load": 32},
    {"id": "node-05", "name": "EDGE_OPTIMIZER",  "type": "server",   "region": "ASIA-SOUTH", "uptime": "97.8%", "latency": "85ms",  "status": "UP", "load": 24},
]


# ── Dependency ────────────────────────────────────────────────────────────────

def get_current_admin_user(
    current_user: User = Depends(deps.get_current_user),
    db: Session = Depends(deps.get_db),
) -> User:
    """Dependency that enforces administrator access, with a second factor when the platform asks for one."""
    try:
        require_admin(db, current_user)
    except HTTPException as exc:
        logger.warning("Admin access refused for %s: %s", current_user.username, exc.detail)
        raise
    return current_user


def is_admin_session(token: str | None) -> bool:
    """The same rule for a connection that stays open: it asks again from time to time."""
    with SessionLocal() as db:
        try:
            user, _scopes = deps.authenticate_token(db, token=token or "")
            require_admin(db, user)
        except HTTPException:
            return False
        return True


# ── Audit log helper ──────────────────────────────────────────────────────────

def add_audit_log(user_id: int, action: str, detail: str, username: str = None) -> None:
    """Write an audit entry to the database."""
    # persist to database
    try:
        from app.models.audit import AuditLog
        db = SessionLocal()
        try:
            db.add(AuditLog(
                user_id=user_id,
                username=username,
                action=action,
                detail=detail,
            ))
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Audit DB write failed: %s", exc)

    logger.info("AUDIT [%s] uid=%s — %s", action, user_id, detail)


def get_audit_logs(limit: int = 50, action_filter: str = None, user_id: int = None):
    """Read recent audit entries from the DB (persistent across restarts)."""
    try:
        from app.models.audit import AuditLog
        from sqlalchemy import desc
        db = SessionLocal()
        try:
            q = db.query(AuditLog).order_by(desc(AuditLog.id))
            if action_filter:
                q = q.filter(AuditLog.action.contains(action_filter))
            if user_id is not None:
                q = q.filter(AuditLog.user_id == user_id)
            return q.limit(limit).all()
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Audit DB read failed: %s", exc)
        return []

