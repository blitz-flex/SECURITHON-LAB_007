import json
from hashlib import sha256
from secrets import token_hex
from urllib.parse import urlsplit

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from webauthn import (
    base64url_to_bytes, generate_authentication_options, generate_registration_options,
    options_to_json, verify_authentication_response, verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url, parse_authentication_credential_json
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app import schemas
from app.api import deps
from app.api.v1.endpoints.auth import note_refusal, start_account_session
from app.api.v1.endpoints.google import begin_flow
from app.core.config import settings
from app.core.email import consume_code, issue_code
from app.core.sandbox import sandbox_manager
from app.crud import user as user_crud
from app.db.session import get_db
from app.models.audit import AuditLog
from app.models.user import AccountAuthenticator, AccountPasskey, AccountRecoveryCode, AccountSession, User
from app.schemas.user import Confirmation
from app.services import account_security as security, account_sessions as sessions, google_oidc
from app.services.notifications import email_confirmation_letter

router = APIRouter()
passkey_login_router = APIRouter()
NO_STORE = {"Cache-Control": "private, no-store"}


class EmailChange(Confirmation):
    email: EmailStr


class EmailCode(BaseModel):
    email: EmailStr
    code: str = Field(min_length=1, max_length=20)


class ConfirmChallenge(BaseModel):
    challenge_id: str = Field(min_length=20, max_length=48)
    code: str = Field(min_length=6, max_length=6)


class CredentialChallenge(BaseModel):
    challenge_id: str = Field(min_length=20, max_length=48)
    credential: dict
    name: str = Field(default="", max_length=60)


class PasskeyName(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")


class PrivacyOptions(BaseModel):
    profile_visible: bool
    avatar_visible: bool = True
    bio_visible: bool = True
    links_visible: bool = True
    use_alias: bool
    alias: str = Field(default="", max_length=32, pattern=r"^(?:[\w -]{2,32})?$")


def session_id(request: Request) -> str:
    value = getattr(request.state, "account_session_id", None)
    if not value:
        raise HTTPException(409, "SECURITY_SIGN_IN_AGAIN")
    return value


def event(db, user, action):
    user_crud.record_security_event(db, user, action)
    db.commit()


def passkey_origin(request):
    # The production relying party is explicit. Development is restricted to loopback.
    url = urlsplit(str(request.base_url).rstrip("/"))
    if settings.DEV_MODE and url.hostname in {"localhost", "127.0.0.1"}:
        origin = f"{url.scheme}://{url.netloc}"
    else:
        origin = settings.WEBAUTHN_ORIGIN.rstrip("/")
        url = urlsplit(origin)
        if url.scheme != "https" or url.path or not url.hostname:
            raise HTTPException(503, "PASSKEY_UNAVAILABLE")
    if request.headers.get("origin") != origin:
        raise HTTPException(400, "PASSKEY_UNAVAILABLE")
    return origin, url.hostname


def privacy_settings(user):
    return {
        "profile_visible": user.public_profile_visible, "avatar_visible": user.public_avatar_visible,
        "bio_visible": user.public_bio_visible, "links_visible": user.public_links_visible,
        "alias": user.leaderboard_alias,
    }


@router.get("")
def overview(request: Request, db: Session = Depends(get_db), user: User = Depends(deps.get_current_user)):
    current = getattr(request.state, "account_session_id", None)
    active = db.scalars(sessions.active_sessions(user).order_by(
        (AccountSession.id == current).desc(), AccountSession.last_active.desc(),
    ))
    return JSONResponse({
        "sessions": [{"id": s.id, "device": s.user_agent, "current": s.id == current,
                      "last_active": s.last_active.isoformat() + "Z"} for s in active],
        "method": security.method_for(db, user),
        "email_mfa": bool(user.is_mfa_enabled),
        "account_deletion_disabled": bool(user.is_superuser),
        "has_password": user.has_password,
        "google": {"available": google_oidc.configured(), "linked": user.google_linked},
        "recovery_codes": db.scalar(select(func.count()).where(AccountRecoveryCode.user_id == user.id)),
        "passkeys": [{"id": p.credential_id, "name": p.name, "created_at": p.created_at.isoformat() + "Z"}
                     for p in user.passkeys],
        "privacy": privacy_settings(user),
    }, headers=NO_STORE)


@router.delete("/sessions/{identifier}")
def end_session(identifier: str, request: Request, response: Response,
                db: Session = Depends(get_db), user: User = Depends(deps.get_current_user)):
    target = sessions.get_session(db, user, identifier)
    if not target:
        raise HTTPException(404, "SESSION_NOT_FOUND")
    db.delete(target)
    event(db, user, "session_ended")
    current = identifier == getattr(request.state, "account_session_id", None)
    if current:
        response.delete_cookie(deps.SESSION_COOKIE)
    return {"signed_out": current}


@router.post("/email-code")
def request_security_code(data: Confirmation, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(deps.get_current_user)):
    security.limit_attempts(db, f"security-email:{user.id}", maximum=3)
    if security.method_for(db, user) != "email":
        raise HTTPException(400, "INCORRECT_CURRENT_PASSWORD")
    security.require_identity(db, user, data.password, deps.current_session_id(request))
    if not issue_code(db, user, "security"):
        raise HTTPException(503, "SECURITY_EMAIL_UNAVAILABLE")
    return {"status": "sent"}


def _email_change_purpose(user, address):
    # A code fits one new address, and signing all sessions out cancels it.
    return f"email-change:{user.session_version}:{address}"


def _require_free_address(db, user, address):
    if db.scalar(select(User.id).where(func.lower(User.email) == address, User.id != user.id)):
        raise HTTPException(400, "EMAIL_ALREADY_REGISTERED")


@router.post("/email")
def request_email_change(data: EmailChange, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(deps.get_current_user)):
    """Step one of changing the e-mail: send a code to the new address."""
    address = data.email.lower()
    if address == user.email.lower():
        raise HTTPException(400, "EMAIL_UNCHANGED")
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    _require_free_address(db, user, address)
    # The address is whatever was typed, so limit both the sender and what one mailbox can receive.
    security.limit_attempts(db, f"email-change:{user.id}", maximum=3)
    security.limit_attempts(db, f"email-change-to:{sha256(address.encode()).hexdigest()[:40]}", maximum=3)
    if not issue_code(db, user, _email_change_purpose(user, address),
                      to=address, letter=email_confirmation_letter(user)):
        raise HTTPException(503, "SECURITY_EMAIL_UNAVAILABLE")
    return {"status": "code_sent"}


@router.post("/email/confirm", response_model=schemas.user.CurrentUserProfile)
def confirm_email_change(data: EmailCode, db: Session = Depends(get_db),
                         user: User = Depends(deps.get_current_user)):
    """Step two: the code proves the new address can be read."""
    address = data.email.lower()
    security.limit_attempts(db, f"email-change-verify:{user.id}")
    if not consume_code(db, user, _email_change_purpose(user, address), data.code):
        raise HTTPException(400, "INVALID_EMAIL_CODE")
    _require_free_address(db, user, address)
    try:
        return user_crud.change_email(db, db_user=user, address=address)
    except IntegrityError as error:  # another account took the address at the same moment
        db.rollback()
        raise HTTPException(400, "EMAIL_ALREADY_REGISTERED") from error


def _require_google() -> None:
    if not google_oidc.configured():
        raise HTTPException(404, "GOOGLE_UNAVAILABLE")


@router.post("/google/link")
def link_google(data: Confirmation, request: Request, response: Response, db: Session = Depends(get_db),
                user: User = Depends(deps.get_current_user)):
    """Return Google's address. The account is connected when the browser comes back from it."""
    _require_google()
    current = session_id(request)
    if user.google_sub:
        raise HTTPException(409, "GOOGLE_ALREADY_CONNECTED")
    security.require_confirmation(db, user, data.password, data.code, session_id=current)
    return {"url": begin_flow(db, request, response, "link", user=user, session_id=current)}


@router.post("/google/unlink")
def unlink_google(data: Confirmation, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(deps.get_current_user)):
    if not user.google_sub:
        raise HTTPException(404, "GOOGLE_NOT_CONNECTED")
    if not user.has_password:  # it would leave no way to sign in
        raise HTTPException(409, "SET_PASSWORD_FIRST")
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    user.google_sub = None
    event(db, user, "google_unlinked")
    return {"status": "unlinked"}


@router.post("/google/reauth")
def start_google_reauthentication(request: Request, response: Response, db: Session = Depends(get_db),
                                  user: User = Depends(deps.get_current_user)):
    """For an account without a password: sign in to the same Google account again."""
    _require_google()
    current = session_id(request)
    if user.has_password or not user.google_sub:
        raise HTTPException(409, "USE_YOUR_PASSWORD")
    security.limit_attempts(db, f"google-reauth:{user.id}", maximum=10)
    return {"url": begin_flow(db, request, response, "reauth", user=user, session_id=current,
                              login_hint=user.google_sub)}


@router.get("/google/reauth")
def google_reauthentication_status(request: Request, db: Session = Depends(get_db),
                                   user: User = Depends(deps.get_current_user)):
    return JSONResponse({"confirmed": security.recently_reauthenticated(db, user, deps.current_session_id(request))},
                        headers=NO_STORE)


@router.post("/authenticator/options")
def authenticator_options(data: Confirmation, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(deps.get_current_user)):
    current = session_id(request)
    security.require_confirmation(db, user, data.password, data.code, session_id=current, allow_recovery=True)
    secret = pyotp.random_base32()
    challenge = security.issue_challenge(db, "authenticator", security.encrypt_authenticator(secret),
                                         user_id=user.id, session_id=current)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name="Securithon Lab")
    return JSONResponse({"challenge_id": challenge, "secret": secret, "uri": uri}, headers=NO_STORE)


@router.post("/authenticator/confirm")
def confirm_authenticator(data: ConfirmChallenge, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(deps.get_current_user)):
    current = session_id(request)
    security.limit_attempts(db, f"totp-setup:{user.id}")
    encrypted = security.consume_challenge(db, data.challenge_id, "authenticator", user_id=user.id, session_id=current)
    counter = security.totp_counter(encrypted, data.code)
    if counter is None:
        raise HTTPException(400, "INVALID_MFA_CODE")
    db.merge(AccountAuthenticator(user_id=user.id, encrypted_secret=encrypted, last_counter=counter))
    codes = security.replace_recovery_codes(db, user)
    event(db, user, "authenticator_enabled")
    return JSONResponse({"codes": codes}, headers=NO_STORE)


@router.post("/authenticator/remove")
def remove_authenticator(data: Confirmation, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(deps.get_current_user)):
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    if not user.authenticator:
        raise HTTPException(404, "AUTHENTICATOR_NOT_FOUND")
    if not user.is_mfa_enabled:
        raise HTTPException(409, "ENABLE_EMAIL_FACTOR_FIRST")
    db.delete(user.authenticator)
    event(db, user, "authenticator_disabled")
    return {"status": "removed"}


@router.post("/recovery-codes")
def recovery_codes(data: Confirmation, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(deps.get_current_user)):
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    if not security.method_for(db, user):
        raise HTTPException(409, "ENABLE_MFA_FIRST")
    codes = security.replace_recovery_codes(db, user)
    event(db, user, "recovery_codes_changed")
    return JSONResponse({"codes": codes}, headers=NO_STORE)


@router.post("/passkeys/options")
def passkey_options(data: Confirmation, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(deps.get_current_user)):
    origin, rp_id = passkey_origin(request)
    current = session_id(request)
    security.require_confirmation(db, user, data.password, data.code, session_id=current)
    options = generate_registration_options(
        rp_id=rp_id, rp_name="Securithon Lab", user_name=user.username,
        user_id=str(user.id).encode(), user_display_name=user.full_name or user.username,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential_id)) for p in user.passkeys],
    )
    challenge = security.issue_challenge(db, "passkey-register", json.dumps([origin, bytes_to_base64url(options.challenge)]),
                                         user_id=user.id, session_id=current)
    return JSONResponse({"challenge_id": challenge, "options": json.loads(options_to_json(options))}, headers=NO_STORE)


@router.post("/passkeys/confirm")
def confirm_passkey(data: CredentialChallenge, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(deps.get_current_user)):
    origin, rp_id = passkey_origin(request)
    saved_origin, challenge = json.loads(security.consume_challenge(
        db, data.challenge_id, "passkey-register", user_id=user.id, session_id=session_id(request),
    ))
    if origin != saved_origin:
        raise HTTPException(400, "PASSKEY_INVALID")
    try:
        verified = verify_registration_response(
            credential=data.credential, expected_challenge=base64url_to_bytes(challenge),
            expected_rp_id=rp_id, expected_origin=origin, require_user_verification=True,
        )
        db.add(AccountPasskey(
            credential_id=bytes_to_base64url(verified.credential_id), public_key=verified.credential_public_key,
            user_id=user.id, sign_count=verified.sign_count, name=data.name.strip() or "Passkey",
        ))
        event(db, user, "passkey_added")
    except (WebAuthnException, ValueError, IntegrityError):
        db.rollback()
        raise HTTPException(400, "PASSKEY_INVALID")
    return {"status": "added"}


def owned_passkey(db, user, identifier):
    key = db.get(AccountPasskey, identifier)
    if not key or key.user_id != user.id:
        raise HTTPException(404, "PASSKEY_NOT_FOUND")
    return key


@router.patch("/passkeys/{identifier}")
def rename_passkey(identifier: str, data: PasskeyName, db: Session = Depends(get_db),
                   user: User = Depends(deps.get_current_user)):
    owned_passkey(db, user, identifier).name = data.name.strip()
    db.commit()
    return {"status": "updated"}


@router.post("/passkeys/{identifier}/remove")
def remove_passkey(identifier: str, data: Confirmation, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(deps.get_current_user)):
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    db.delete(owned_passkey(db, user, identifier))
    event(db, user, "passkey_removed")
    return {"status": "removed"}


@passkey_login_router.post("/options")
def passkey_login_options(request: Request, db: Session = Depends(get_db)):
    origin, rp_id = passkey_origin(request)
    security.limit_attempts(db, f"passkey:{request.client.host if request.client else 'unknown'}", maximum=30)
    options = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
    challenge = security.issue_challenge(db, "passkey-login", json.dumps([origin, bytes_to_base64url(options.challenge)]))
    return JSONResponse({"challenge_id": challenge, "options": json.loads(options_to_json(options))}, headers=NO_STORE)


@passkey_login_router.post("/confirm")
def confirm_passkey_login(data: CredentialChallenge, request: Request, response: Response, db: Session = Depends(get_db)):
    origin, rp_id = passkey_origin(request)
    saved_origin, challenge = json.loads(security.consume_challenge(db, data.challenge_id, "passkey-login"))
    if origin != saved_origin:
        raise HTTPException(400, "PASSKEY_INVALID")
    user = None
    try:
        credential = parse_authentication_credential_json(data.credential)
        key = db.scalar(select(AccountPasskey).where(
            AccountPasskey.credential_id == bytes_to_base64url(credential.raw_id),
        ).with_for_update())
        user = db.get(User, key.user_id) if key else None
        if not user or not user.is_active or credential.response.user_handle != str(user.id).encode():
            raise ValueError
        verification = verify_authentication_response(
            credential=credential, expected_challenge=base64url_to_bytes(challenge), expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=key.public_key,
            credential_current_sign_count=key.sign_count, require_user_verification=True,
        )
        key.sign_count = verification.new_sign_count
    except (WebAuthnException, ValueError):
        note_refusal(db, request, user, "passkey" if user is None or user.is_active else "blocked")
        raise HTTPException(400, "PASSKEY_INVALID")
    return start_account_session(db, request, response, user)


@router.put("/privacy")
def update_privacy(data: PrivacyOptions, db: Session = Depends(get_db), user: User = Depends(deps.get_current_user)):
    user.public_profile_visible = data.profile_visible
    user.public_avatar_visible = data.avatar_visible
    user.public_bio_visible = data.bio_visible
    user.public_links_visible = data.links_visible
    user.leaderboard_alias = (
        data.alias.strip() or user.leaderboard_alias or f"Operator-{token_hex(4)}"
    ) if data.use_alias else None
    db.commit()
    return privacy_settings(user)


@router.post("/export")
def export_data(data: Confirmation, request: Request, db: Session = Depends(get_db),
                user: User = Depends(deps.get_current_user)):
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    payload = {
        "profile": {field: getattr(user, field) for field in
                    ("username", "full_name", "email", "google_sub", "profile_bio", "github_url", "portfolio_url",
                     "avatar_photo")},
        "preferences": {**privacy_settings(user), "notifications": json.loads(user.notification_preferences or "{}"),
                        "mentor_history_enabled": user.mentor_history_enabled},
        "plan": "pro" if user.is_pro else "free",
        "points": user.points,
        "completed_labs": user_crud.get_solved_labs(user),
        "attempts": [{"challenge_id": a.challenge_id, "count": a.attempts_count, "completed": a.is_success,
                      "last_successful_code": a.last_successful_code} for a in user.challenge_attempts],
        "mentor_saved_questions": [{"challenge_id": q.challenge_id, "questions": json.loads(q.chat_history)}
                                   for q in user.ai_mentor_quotas if q.chat_history],
    }
    event(db, user, "data_exported")
    return JSONResponse(payload, headers={**NO_STORE, "Content-Disposition": 'attachment; filename="securithon-account.json"'})


@router.post("/delete")
def delete_account(data: Confirmation, request: Request, response: Response, db: Session = Depends(get_db),
                   user: User = Depends(deps.get_current_user)):
    if user.is_superuser:
        raise HTTPException(403, "ADMIN_SELF_DELETE_DISABLED")
    security.require_confirmation(db, user, data.password, data.code, session_id=deps.current_session_id(request))
    identifier = user.id
    db.execute(update(AuditLog).where(AuditLog.user_id == identifier).values(
        user_id=None, username=None, ip_address=None, detail=None,
    ))
    db.delete(user)
    db.flush()
    user_crud.update_ranks(db)
    db.commit()
    sandbox_manager.remove_user_labs(identifier)
    response.delete_cookie(deps.SESSION_COOKIE)
    return {"status": "deleted"}
