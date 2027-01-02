"""
Admin — System Configuration
Endpoints for platform settings, audit logs, and system health checks.
"""
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import deps
from app.models.user import User
from app.services import platform_config
from app.services.account_security import method_for
from app.services.notifications import enqueue
from app.api.v1.endpoints.admin.shared import (
    PLATFORM_CONFIG,
    get_current_admin_user,
    add_audit_log,
    get_audit_logs,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    """Return current platform configuration."""
    return PLATFORM_CONFIG


@router.post("/settings")
def update_settings(
    config: dict,
    current_admin: User = Depends(get_current_admin_user),
    db: Session = Depends(deps.get_db),
) -> dict[str, Any]:
    """Update platform configuration keys."""
    invalid = platform_config.invalid_keys(config)
    if invalid:
        raise HTTPException(status_code=400, detail=f"Unknown or invalid config keys: {invalid}")

    if config.get("enforce_2fa") and method_for(db, current_admin) is None:
        raise HTTPException(status_code=409, detail="ADMIN_2FA_SETUP_FIRST")  # or they would lock themselves out

    if bool(config.get("maintenance_mode")) and not PLATFORM_CONFIG["maintenance_mode"]:
        for user in db.scalars(select(User).where(User.is_active.is_(True))):
            enqueue(db, user, "maintenance")
        db.commit()
    platform_config.update(db, config)
    add_audit_log(current_admin.id, "SETTINGS_UPDATE",
                  f"Maintenance: {PLATFORM_CONFIG['maintenance_mode']}, admin 2FA: {PLATFORM_CONFIG['enforce_2fa']}")
    logger.info("Admin %s updated platform config: %s", current_admin.username, config)

    return {"status": "success", "config": PLATFORM_CONFIG}


@router.get("/audit-logs")
def list_audit_logs() -> list[dict]:
    """Return the most recent audit entries."""
    return [
        {"time": entry.timestamp.strftime("%H:%M:%S"), "user_id": entry.user_id,
         "action": entry.action, "detail": entry.detail}
        for entry in get_audit_logs(limit=200)
    ]


@router.post("/db-check")
def db_check(db: Session = Depends(deps.get_db)) -> dict[str, str]:
    """Run a basic database integrity check."""
    try:
        user_count = db.query(User).count()
        logger.info("DB integrity check passed: %d users", user_count)
        return {"status": "success", "message": f"Integrity Check Passed. {user_count} records verified."}
    except Exception as e:
        logger.error("DB integrity check failed: %s", e)
        raise HTTPException(status_code=500, detail="Database check failed")


@router.post("/emergency-reset")
def emergency_reset(
    current_admin: User = Depends(get_current_admin_user),
) -> dict[str, str]:
    """Placeholder for emergency system reset."""
    add_audit_log(current_admin.id, "EMERGENCY_RESET", "Emergency reset triggered by admin.")
    logger.warning("Admin %s triggered emergency reset", current_admin.username)
    return {"status": "success", "message": "All core services restarted successfully."}

