"""
Authentication Router
Uses CRUDUser repository — no direct db.query() calls here.
"""
from datetime import timedelta
from hashlib import sha256

from app.core.email import issue_code, consume_code, email_configured
from app.core.sandbox import sandbox_manager
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app import crud, schemas
from app.api import deps
from app.api.v1.endpoints.admin.shared import PLATFORM_CONFIG
from app.core import security
from app.core.config import settings
from app.db.session import get_db, utc_now
from app.services import account_security, account_sessions, registration, sign_in_log

router = APIRouter()


@router.post("/register", response_model=schemas.user.User,
             responses={202: {"description": "A code was sent to the address; confirm it to create the account."}})
def register(user_in: schemas.user.UserCreate, request: Request, db: Session = Depends(get_db)) -> Any:
    """Register a new account, or with mail delivery configured, send the code that confirms it."""
    registration.require_open()
    registration.require_available(db, user_in.username, user_in.email)
    if not email_configured():
        return registration.create_account(
            db, username=user_in.username, email=user_in.email, full_name=user_in.full_name,
            hashed_password=security.get_password_hash(user_in.password),
        )
    identifier = registration.send_code(
        db, user_in, client=deps.client_address(request),
        language="ka" if request.cookies.get("language") == "ka" else "en",
    )
    return JSONResponse({"status": "code_sent", "registration_id": identifier}, status_code=202)


@router.post("/register/confirm", response_model=schemas.user.User)
def confirm_registration(data: schemas.user.RegistrationCode, db: Session = Depends(get_db)) -> Any:
    """Create the account once the mailed code is entered."""
    return registration.confirm(db, data.registration_id, data.code)


@router.post("/login/access-token", response_model=schemas.token.Token)
def login_access_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    form_data: OAuth2PasswordRequestForm = Depends(),
    x_mfa_code: Optional[str] = Header(None, alias="X-MFA-Code"),
) -> Any:
    """Authenticate and return a JWT access token."""
    db_user = crud.user.get_by_username(db, username=form_data.username)

    if not account_security.check_password_login(
        db, db_user, username=form_data.username, password=form_data.password,
        address=deps.client_address(request),
        maximum=int(PLATFORM_CONFIG["max_login_attempts"]),
    ):
        note_refusal(db, request, db_user, "password" if db_user else "unknown")
        raise HTTPException(status_code=400, detail="Incorrect username or password")

    if not db_user.is_active:
        note_refusal(db, request, db_user, "blocked")
        raise HTTPException(400, "Inactive user")

    method = account_security.method_for(db, db_user)
    if method:
        if not x_mfa_code:
            raise HTTPException(400, account_security.ask_for_second_factor(db, db_user, method))
        require_second_factor(db, request, db_user, method, x_mfa_code)
    return start_account_session(db, request, response, db_user)


def note_refusal(db, request: Request, user, reason: str) -> None:
    """Administrators see who was refused and why; the person signing in only hears what they always did."""
    sign_in_log.record(db, user, reason, address=deps.client_address(request),
                       agent=request.headers.get("user-agent", ""))


def require_second_factor(db, request: Request, user, method: str, code: str) -> None:
    try:
        account_security.check_second_factor(db, user, method, code)
    except HTTPException as refusal:
        if refusal.status_code == 400:
            note_refusal(db, request, user, "second_factor")
        raise


def start_account_session(db, request, response, user):
    session = account_sessions.create_session(db, user, request)
    crud.user.record_security_event(db, user, "signed_in")
    db.commit()
    return _session_response(response, user, session)


def _session_response(response: Response, user, session) -> dict:
    remaining = session.expires_at - utc_now()
    lifetime = min(remaining, timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    token = security.create_access_token(user.username, expires_delta=lifetime,
                                         version=user.session_version, session_id=session.id)
    response.set_cookie(deps.SESSION_COOKIE, token, httponly=True, samesite="lax",
                        secure=settings.COOKIE_SECURE, max_age=int(lifetime.total_seconds()))
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token, "token_type": "bearer", "expires_in": int(lifetime.total_seconds())}


@router.post("/refresh", response_model=schemas.token.Token, response_model_exclude_none=True)
def refresh_access_token(request: Request, response: Response, db: Session = Depends(get_db),
                         current_user=Depends(deps.get_current_user)):
    session_id = getattr(request.state, "account_session_id", None)
    if not session_id:
        # Previously issued tokens can upgrade during their original lifetime.
        session = account_sessions.create_session(db, current_user, request)
        db.commit()
    else:
        session = account_sessions.get_session(db, current_user, session_id)
        if not session:
            raise HTTPException(401, "Session expired")
    issued = _session_response(response, current_user, session)
    if not request.headers.get("Authorization"):
        # A page renewing its cookie must not receive the credential the cookie hides from scripts.
        del issued["access_token"]
    return issued


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           current_user=Depends(deps.get_current_user)):
    session_id = getattr(request.state, "account_session_id", None)
    if session_id:
        session = account_sessions.get_session(db, current_user, session_id)
        if session is not None:
            db.delete(session)
    else:
        account_sessions.revoke_all(db, current_user)
    crud.user.record_security_event(db, current_user, "session_ended" if session_id else "sessions_ended")
    db.commit()
    sandbox_manager.remove_user_labs(current_user.id)
    response.delete_cookie(deps.SESSION_COOKIE)
    return {"status": "signed_out"}


@router.post("/logout/all")
def logout_all(response: Response, db: Session = Depends(get_db), current_user=Depends(deps.get_current_user)):
    account_sessions.revoke_all(db, current_user)
    current_user.last_active = None
    crud.user.record_security_event(db, current_user, "sessions_ended")
    db.commit()
    sandbox_manager.remove_user_labs(current_user.id)
    response.delete_cookie(deps.SESSION_COOKIE)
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

    account_key = sha256(account.casefold().encode()).hexdigest()[:40]
    account_security.limit_attempts(db, f"reset-request:{account_key}", maximum=3)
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
    new_password = str(reset_in.get("new_password") or "")

    if not account or not otp_code or not new_password:
        raise HTTPException(status_code=400, detail="ALL_FIELDS_REQUIRED")

    try:
        security.require_valid_password(new_password)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error

    db_user = crud.user.get_by_username(db, username=account)
    if not db_user:
        db_user = crud.user.get_by_email(db, email=account)

    account_key = sha256(account.casefold().encode()).hexdigest()[:40]
    account_security.limit_attempts(db, f"reset-confirm:{account_key}")
    if not db_user or not db_user.is_active or not consume_code(db, db_user, "reset", otp_code):
        raise HTTPException(400, "INVALID_OTP_CODE")

    if account_security.method_for(db, db_user) == "totp":
        factor_code = str(reset_in.get("factor_code") or "")[:60]
        if not (account_security.consume_authenticator(db, db_user, factor_code)
                or account_security.consume_recovery_code(db, db_user, factor_code)):
            raise HTTPException(400, "AUTHENTICATOR_CODE_REQUIRED")
    account_sessions.revoke_all(db, db_user)
    # Update password
    hashed_password = security.get_password_hash(new_password)
    db_user.hashed_password = hashed_password
    crud.user.record_security_event(db, db_user, "password_reset")
    db.add(db_user)
    db.commit()
    sandbox_manager.remove_user_labs(db_user.id)

    return {"status": "success", "message": "Password reset successfully. You can now login."}

