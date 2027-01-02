"""
Admin — Copies of the Database
Making, listing, downloading, restoring and deleting them.

A copy holds the data of everybody, so it leaves the server, replaces the database or is deleted
only after the administrator has confirmed who they are once more.
"""
import logging
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api import deps
from app.api.v1.endpoints.admin.shared import PLATFORM_CONFIG, add_audit_log, get_current_admin_user
from app.core.sandbox import sandbox_manager
from app.db.session import SessionLocal, engine
from app.models.user import User
from app.schemas.user import Confirmation
from app.services import backups, platform_config
from app.services.account_security import require_confirmation

logger = logging.getLogger(__name__)
router = APIRouter()


def _send_to_cloud(path: Path) -> str:
    """Copy it to the S3 bucket, if there is one. The answer goes to the end of the message."""
    bucket = os.getenv("S3_BACKUP_BUCKET")
    if not bucket:
        return " (Saved locally to Vault. Configure S3_BACKUP_BUCKET for Cloud auto-sync)"
    try:
        import boto3
        key = f"backups/{path.name}"
        boto3.client(
            "s3",
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
            region_name=os.getenv("AWS_REGION", "us-east-1"),
        ).upload_file(str(path), bucket, key)
        logger.info("Backup uploaded to Cloud S3 bucket %s: %s", bucket, key)
        return f" (Uploaded to Cloud S3: s3://{bucket}/{key})"
    except Exception as error:
        logger.warning("Cloud S3 upload failed (fallback to local): %s", error)
        return " (Cloud sync pending - saved locally)"


@contextmanager
def _refusing_bad_copies():
    try:
        yield
    except backups.BadCopy as refusal:
        raise HTTPException(409, str(refusal)) from refusal
    except TimeoutError as error:
        raise HTTPException(409, "DATABASE_BUSY") from error


@router.post("/system/backup")
def system_backup(current_admin: User = Depends(get_current_admin_user)) -> dict[str, str]:
    """Make a copy of the database as it is now."""
    with _refusing_bad_copies():
        path = backups.create()
    message = f"Backup snapshot archived: {path.name}{_send_to_cloud(path)}"
    add_audit_log(current_admin.id, "DB_BACKUP", f"Archived snapshot {path.name}")
    logger.info("Admin %s generated DB backup: %s", current_admin.username, path.name)
    return {"status": "success", "message": message, "filename": path.name}


@router.get("/system/backups")
def list_backups() -> dict[str, Any]:
    """The copies on this server. Another database than SQLite is copied with its own tools."""
    supported = backups.supported()
    return {"supported": supported, "copies": backups.all_copies() if supported else []}


def _existing(name: str) -> Path:
    path = backups.find(name)
    if path is None:
        raise HTTPException(404, "BACKUP_NOT_FOUND")
    return path


@router.get("/system/backups/{name}")
def compare_backup(path: Path = Depends(_existing), admin: User = Depends(get_current_admin_user)) -> dict[str, Any]:
    """How a copy differs from the database, to decide whether to restore it."""
    with _refusing_bad_copies():
        return backups.compare(path, admin.username)


def _confirmed(data: Confirmation, request: Request, db: Session = Depends(deps.get_db),
               admin: User = Depends(get_current_admin_user)) -> User:
    require_confirmation(db, admin, data.password, data.code, session_id=deps.current_session_id(request))
    db.commit()  # the code is used up, and the database is free for whoever writes next
    return admin


@router.post("/system/backups/{name}/download", response_class=FileResponse)
def download_backup(path: Path = Depends(_existing), admin: User = Depends(_confirmed)) -> FileResponse:
    add_audit_log(admin.id, "DB_BACKUP_DOWNLOAD", f"Downloaded snapshot {path.name}")
    logger.warning("Admin %s downloaded DB backup %s", admin.username, path.name)
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=path.name,
                        headers={"Cache-Control": "private, no-store"})


@router.post("/system/backups/{name}/delete")
def delete_backup(path: Path = Depends(_existing), admin: User = Depends(_confirmed)) -> dict[str, str]:
    path.unlink(missing_ok=True)
    add_audit_log(admin.id, "DB_BACKUP_DELETE", f"Deleted snapshot {path.name}")
    logger.warning("Admin %s deleted DB backup %s", admin.username, path.name)
    return {"status": "success"}


@contextmanager
def _closed_to_students():
    """Nobody should work on data that are about to be replaced. What is stored decides again afterwards."""
    PLATFORM_CONFIG["maintenance_mode"] = True
    try:
        yield
    finally:
        with SessionLocal() as db:
            platform_config.reload(db)


@router.post("/system/backups/{name}/restore")
def restore_backup(response: Response, path: Path = Depends(_existing), db: Session = Depends(deps.get_db),
                   admin: User = Depends(_confirmed)) -> dict[str, str]:
    """Go back to a copy. What is there now is copied first, and everybody has to sign in again."""
    number, name = admin.id, admin.username
    db.close()
    with _refusing_bad_copies(), _closed_to_students():
        before = backups.restore(path, admin_id=number, admin_name=name)
        engine.dispose()  # new connections, which know nothing of the old file
    sandbox_manager.cleanup_all()
    logger.warning("Admin %s restored DB backup %s", name, path.name)
    response.delete_cookie(deps.SESSION_COOKIE)
    return {"status": "success", "before": before.name}
