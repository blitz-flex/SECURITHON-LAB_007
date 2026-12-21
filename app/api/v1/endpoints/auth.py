"""
Authentication Router
Uses CRUDUser repository — no direct db.query() calls here.
"""
from app.core.email import issue_code, consume_code
from app.core.sandbox import sandbox_manager
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app import crud, schemas
from app.api import deps
from app.core import security
from app.core.config import settings
from app.db.session import get_db

router = APIRouter()


@router.post("/register", response_model=schemas.user.User)
def register(user_in: schemas.user.UserCreate, db: Session = Depends(get_db)) -> Any:
    """Register a new user account."""
    if user_in.username.casefold() == "admin":
        raise HTTPException(400, "Username unavailable")
    existing = crud.user.get_by_username_or_email(
        db, username=user_in.username, email=user_in.email
    )
    if existing:
        raise HTTPException(
            status_code=400,
            detail="User with this username or email already exists.",
        )
    return crud.user.create(db, obj_in=user_in)


@router.post("/login/access-token", response_model=schemas.token.Token)
def login_access_token(
    response: Response,
    db: Session = Depends(get_db),
    form_data: OAuth2PasswordRequestForm = Depends(),
    x_mfa_code: Optional[str] = Header(None, alias="X-MFA-Code"),
) -> Any:
    """Authenticate and return a JWT access token."""
    db_user = crud.user.get_by_username(db, username=form_data.username)

    if not db_user or not security.verify_password(form_data.password, db_user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect username or password")

    if not db_user.is_active:
        raise HTTPException(400, "Inactive user")

    if db_user.is_mfa_enabled:
        if not x_mfa_code or not consume_code(db, db_user, "login", x_mfa_code):
            if not issue_code(db, db_user, "login"):
                raise HTTPException(503, "Email verification is unavailable")
            raise HTTPException(400, "INVALID_MFA_CODE" if x_mfa_code else "MFA_REQUIRED")
    crud.user.record_security_event(db, db_user, "signed_in")
    db.commit()
    return _session_response(response, db_user)


def _session_response(response: Response, user) -> dict:
    token = security.create_access_token(user.username, version=user.session_version)
    response.set_cookie("access_token", token, httponly=True, samesite="lax",
                        secure=settings.COOKIE_SECURE, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    return {"access_token": token, "token_type": "bearer"}


@router.post("/refresh", response_model=schemas.token.Token)
def refresh_access_token(response: Response, current_user=Depends(deps.get_current_user)):
    return _session_response(response, current_user)


@router.post("/logout")
def logout(response: Response, db: Session = Depends(deps.get_db),
           current_user=Depends(deps.get_current_user)):
    current_user.session_version += 1
    current_user.last_active = None
    crud.user.record_security_event(db, current_user, "sessions_ended")
    db.commit()
    sandbox_manager.remove_user_labs(current_user.id)
    response.delete_cookie("access_token")
    return {"status": "signed_out"}


@router.post("/password-reset/request", response_model=dict)
def request_password_reset(
    *,
    db: Session = Depends(deps.get_db),
    account_in: dict,
) -> Any:
    """Send OTP code for password reset to user's registered Email."""

    account = (account_in.get("account") or "").strip()
    if not account:
        raise HTTPException(status_code=400, detail="ACCOUNT_REQUIRED")

    db_user = crud.user.get_by_username(db, username=account)
    if not db_user:
        db_user = crud.user.get_by_email(db, email=account)

    if db_user and db_user.is_active:
        issue_code(db, db_user, "reset")
    return {"status": "otp_requested", "message": "If available, a verification code will arrive by email."}


@router.post("/password-reset/confirm", response_model=dict)
def confirm_password_reset(
    *,
    db: Session = Depends(deps.get_db),
    reset_in: dict,
) -> Any:
    """Verify OTP code and reset password for the account."""
    account = (reset_in.get("account") or "").strip()
    otp_code = (reset_in.get("code") or "").strip()
    new_password = (reset_in.get("new_password") or "").strip()

    if not account or not otp_code or not new_password:
        raise HTTPException(status_code=400, detail="ALL_FIELDS_REQUIRED")

    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="PASSWORD_TOO_SHORT")

    db_user = crud.user.get_by_username(db, username=account)
    if not db_user:
        db_user = crud.user.get_by_email(db, email=account)

    if not db_user or not db_user.is_active or not consume_code(db, db_user, "reset", otp_code):
        raise HTTPException(400, "INVALID_OTP_CODE")

    db_user.session_version += 1
    # Update password
    hashed_password = security.get_password_hash(new_password)
    db_user.hashed_password = hashed_password
    crud.user.record_security_event(db, db_user, "password_reset")
    db.add(db_user)
    db.commit()
    sandbox_manager.remove_user_labs(db_user.id)

    return {"status": "success", "message": "Password reset successfully. You can now login."}

