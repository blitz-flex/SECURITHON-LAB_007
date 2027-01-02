"""
Users Router
Uses CRUDUser repository — no direct db.query() calls here.
MFA request/response schemas are defined locally (small, endpoint-specific models).
"""
from base64 import b64decode, b64encode
from io import BytesIO
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select, update
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app import crud, schemas
from app.services.account_security import has_admin_access, limit_attempts, require_confirmation
from app.services import notifications
from app.api import deps
from app.core.email import issue_code, consume_code
from app.models.user import AccountAuthenticator, AccountNotification, AccountRecoveryCode, User
from app.services.tactical_stats_service import (
    compute_tactical_stats,
    leaderboard_lab_ids,
    solved_valid_count,
)

router = APIRouter()


# ── Local request schemas (endpoint-specific, not domain models) ─────────────

class MfaCodeVerify(BaseModel):
    code: str

class MfaToggle(BaseModel):
    enabled: bool
    security_code: str = Field(default="", max_length=60)
    current_password: str = ""

class NotificationPreferences(BaseModel):
    email_security: bool
    email_labs: bool
    email_rank: bool
    email_ai_quota: bool
    in_app_alerts: bool
    email_maintenance: bool = notifications.DEFAULT_PREFERENCES["email_maintenance"]
    email_messages: bool = notifications.DEFAULT_PREFERENCES["email_messages"]


class LabProgressSync(BaseModel):
    solved_ids: list[str] = []


# ── Profile ──────────────────────────────────────────────────────────────────

@router.get("/me", response_model=schemas.user.CurrentUserProfile)
def read_user_me(
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Return the currently authenticated user's profile."""
    return current_user


@router.get("/me/security-events", response_model=list[schemas.user.SecurityEvent])
def read_security_events(
    response: Response,
    current_user: User = Depends(deps.get_current_user),
    db: Session = Depends(deps.get_db),
):
    """Return the signed-in user's recent account security events."""
    response.headers["Cache-Control"] = "private, no-store"
    return crud.user.get_recent_security_events(db, current_user.id)


AVATAR_MAX_BYTES = 4 * 1024 * 1024
AVATAR_MAX_PIXELS = 16_000_000
AVATAR_CACHE_HEADERS = {"Cache-Control": "private, no-store"}


async def read_avatar_upload(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > AVATAR_MAX_BYTES:
            raise HTTPException(413, "AVATAR_TOO_LARGE")
        data.extend(chunk)
    return bytes(data)


def avatar_response(photo: str | None) -> Response:
    if not photo:
        return Response(status_code=204, headers=AVATAR_CACHE_HEADERS)
    return Response(b64decode(photo), media_type="image/jpeg", headers=AVATAR_CACHE_HEADERS)


@router.get("/me/avatar", response_class=Response)
def read_avatar(current_user: User = Depends(deps.get_current_user)) -> Response:
    return avatar_response(current_user.avatar_photo)


@router.get("/avatars/{username}", response_class=Response)
def read_account_avatar(
    username: str,
    viewer: User = Depends(deps.get_current_user),
    db: Session = Depends(deps.get_db),
) -> Response:
    photo = crud.user.get_avatar_photo(db, username, include_private=viewer.username == username or has_admin_access(db, viewer))
    return avatar_response(photo)


@router.get("/profiles/{username}")
def read_visible_profile(username: str, response: Response, db: Session = Depends(deps.get_db),
                         viewer: User = Depends(deps.get_current_user)):
    profile = crud.user.get_by_username(db, username)
    if not profile or not profile.is_active or (
        viewer.id != profile.id and (not profile.public_profile_visible or profile.leaderboard_alias)
    ):
        raise HTTPException(404, "Profile not found")
    response.headers["Cache-Control"] = "private, no-store"
    own = viewer.id == profile.id
    return {
        "username": profile.username, "full_name": profile.full_name,
        "bio": profile.profile_bio if own or profile.public_bio_visible else None,
        "github_url": profile.github_url if own or profile.public_links_visible else None,
        "portfolio_url": profile.portfolio_url if own or profile.public_links_visible else None,
        "has_avatar": bool(profile.has_avatar and (own or profile.public_avatar_visible)),
    }


@router.put("/me/avatar", response_class=Response)
def update_avatar(
    current_user: User = Depends(deps.get_current_user),
    upload: bytes = Depends(read_avatar_upload),
    db: Session = Depends(deps.get_db),
) -> Response:
    try:
        with Image.open(BytesIO(upload), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > AVATAR_MAX_PIXELS:
                raise HTTPException(413, "AVATAR_TOO_LARGE")
            normalized = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (256, 256))
            output = BytesIO()
            normalized.save(output, format="JPEG", quality=86)
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "AVATAR_TOO_LARGE") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(415, "AVATAR_INVALID_IMAGE") from exc

    photo = output.getvalue()
    current_user.avatar_photo = b64encode(photo).decode("ascii")
    db.commit()
    return Response(photo, media_type="image/jpeg", headers=AVATAR_CACHE_HEADERS)


@router.get("/me/tactical-stats", response_model=dict)
def read_tactical_stats(
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Dashboard Tactical Status: lab completion, MFA health, skill matrix."""
    return compute_tactical_stats(current_user)


@router.get("/leaderboard", response_model=dict)
def read_leaderboard(
    limit: int = 100,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
    include_leaders: bool = False,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Global leaderboard ranked by real XP, with the caller's own row attached."""
    limit = max(1, min(limit, 200))
    viewer_id = current_user.id
    players, total_players = crud.user.get_leaderboard(
        db, viewer_id=viewer_id, limit=limit, offset=offset, include_leaders=include_leaders
    )
    lab_ids = leaderboard_lab_ids()
    total_labs = len(lab_ids)

    def _row(user: Row) -> dict:
        solved = solved_valid_count(user, lab_ids)
        points = int(user.points or 0)
        security = round((solved / total_labs) * 100) if total_labs else 0
        efficiency_count = user.leaderboard_efficiency_count or 0
        clean_code_count = user.leaderboard_clean_code_count or 0
        efficiency = (
            round((user.leaderboard_efficiency_total or 0) / efficiency_count)
            if efficiency_count
            else None
        )
        clean_code = (
            round((user.leaderboard_clean_code_total or 0) / clean_code_count)
            if clean_code_count
            else None
        )
        return {
            "rank": user.rank,
            "username": user.leaderboard_alias or user.username,
            "full_name": user.leaderboard_alias or (user.full_name if user.public_profile_visible else None) or user.username,
            "has_avatar": bool(user.has_avatar and user.public_profile_visible and user.public_avatar_visible and not user.leaderboard_alias),
            "profile_visible": bool(user.public_profile_visible and not user.leaderboard_alias),
            "is_alias": bool(user.leaderboard_alias),
            "points": points,
            "labs_solved": solved,
            "labs_total": total_labs,
            "security": security,
            "efficiency": efficiency,
            "clean_code": clean_code,
            "total": points,
            "delta": user.delta,
            "is_me": user.id == viewer_id,
        }

    rows = [_row(user) for user in players]
    me = next((row for row in rows if row["is_me"]), None)

    result = {
        "total_players": total_players,
        "labs_total": total_labs,
        "top": [row for row in rows if offset < row["rank"] <= offset + limit],
        "me": me,
    }
    if include_leaders:
        result["leaders"] = [row for row in rows if row["rank"] <= 3]
    return result


@router.post("/me/lab-progress/sync", response_model=dict)
def sync_lab_progress(
    *,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    body: LabProgressSync,
) -> Any:
    """Return server-authoritative progress without trusting client-side solved ids."""
    return compute_tactical_stats(current_user)


@router.put("/me", response_model=schemas.user.CurrentUserProfile)
def update_user_me(
    *,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    user_in: schemas.user.UserProfileUpdate,
) -> Any:
    """Update display name, profile details and/or password. The e-mail has its own two-step change."""
    if user_in.email and user_in.email.lower() != current_user.email.lower():
        raise HTTPException(400, "EMAIL_CHANGE_NEEDS_CODE")
    if user_in.password is not None:
        require_confirmation(db, current_user, user_in.current_password or "", user_in.security_code,
                             session_id=deps.current_session_id(request))
    updated = crud.user.update_profile(db, db_user=current_user, obj_in=user_in)
    if user_in.password is not None:
        from app.core.sandbox import sandbox_manager
        sandbox_manager.remove_user_labs(updated.id)
    return updated





# ── MFA Setup ────────────────────────────────────────────────────────────────

@router.post("/me/mfa-setup", response_model=dict)
def mfa_setup(
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    limit_attempts(db, f"mfa-setup:{current_user.id}", maximum=3)
    if not issue_code(db, current_user, "setup"):
        raise HTTPException(503, "Email verification is unavailable")
    return {
        "status": "otp_sent",
        "message": f"Verification code sent to {current_user.email}",
    }



# ── MFA Verify ───────────────────────────────────────────────────────────────

@router.post("/me/mfa-verify", response_model=dict)
def mfa_verify(
    *,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    verify_in: MfaCodeVerify,
) -> Any:
    limit_attempts(db, f"mfa-verify:{current_user.id}")
    if not consume_code(db, current_user, "setup", verify_in.code):
        raise HTTPException(400, "Invalid or expired verification code")
    crud.user.enable_mfa(db, db_user=current_user)
    return {"status": "success", "message": "MFA enabled successfully"}


# ── MFA Toggle ───────────────────────────────────────────────────────────────

@router.put("/me/mfa-email", response_model=dict)
def toggle_mfa(
    *,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    mfa_in: MfaToggle,
) -> Any:
    """Enable or disable MFA for the current user."""
    if mfa_in.enabled:
        raise HTTPException(400, "Verify the email code to enable MFA")
    require_confirmation(db, current_user, mfa_in.current_password, mfa_in.security_code,
                         session_id=deps.current_session_id(request))
    if db.get(AccountAuthenticator, current_user.id) is None:
        db.execute(delete(AccountRecoveryCode).where(AccountRecoveryCode.user_id == current_user.id))
    crud.user.set_mfa_enabled(db, db_user=current_user, enabled=mfa_in.enabled)
    status_str = "enabled" if mfa_in.enabled else "disabled"
    return {"status": "success", "message": f"MFA {status_str} successfully."}


@router.post("/me/deduct-points", response_model=dict)
def deduct_points(
    *,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    amount: int,
) -> Any:
    """Deduct points from the current user's balance."""
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid amount")
    if (current_user.points or 0) < amount:
        raise HTTPException(status_code=400, detail="Insufficient points")
    new_points = max(0, (current_user.points or 0) - amount)
    crud.user.update_points(db, db_user=current_user, points=new_points)
    return {"status": "success", "points": new_points}


@router.get("/me/notifications", response_model=NotificationPreferences)
def get_notifications(
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Fetch current notification preferences."""
    return notifications.preferences(current_user)


@router.patch("/me/notifications", response_model=NotificationPreferences)
def update_notifications(
    *,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
    prefs_in: NotificationPreferences,
) -> Any:
    """Update notification preferences."""
    prefs = {**notifications.preferences(current_user), **prefs_in.model_dump(exclude_unset=True)}
    notifications.apply_preferences(db, current_user, prefs)
    db.commit()
    return prefs


@router.get("/me/notices")
def read_notices(
    response: Response,
    request: Request,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    language = "ka" if request.cookies.get("language") == "ka" else "en"
    if current_user.notification_language != language:
        current_user.notification_language = language
        db.commit()
    if not notifications.preferences(current_user)["in_app_alerts"]:
        return []
    # A message from an administrator first. Of the others only the newest: what is older may be out of date.
    items = db.scalars(select(AccountNotification).where(
        AccountNotification.user_id == current_user.id, AccountNotification.unread.is_(True),
    ).order_by((AccountNotification.kind == "message").desc(), AccountNotification.id.desc()).limit(1))
    return [notifications.notification_text(item, language) for item in items]


@router.post("/me/notices/{notification_id}/read", status_code=204)
def mark_notice_read(
    notification_id: int,
    db: Session = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user),
):
    """Dismiss the notice on screen together with the older ones waiting behind it, but no unseen message."""
    db.execute(update(AccountNotification).where(
        AccountNotification.user_id == current_user.id, AccountNotification.id <= notification_id,
        or_(AccountNotification.id == notification_id, AccountNotification.kind != "message"),
    ).values(unread=False))
    db.commit()
    return Response(status_code=204)
