from base64 import urlsafe_b64encode
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_hex, token_urlsafe

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import settings
from app.core.email import consume_code, issue_code
from app.core.security import get_password_hash, verify_password
from app.db.session import utc_now
from app.models.user import (
    AccountAuthenticator, AccountRecoveryCode, AccountSecurityChallenge, AccountSecurityRate, AccountSession,
)
from app.services.platform_config import PLATFORM_CONFIG


def _rate_window() -> int:
    return int((utc_now() - datetime(1970, 1, 1)).total_seconds()) // 300


def purge_expired_security_state(db):
    db.execute(delete(AccountSecurityRate).where(AccountSecurityRate.window < _rate_window() - 1))
    db.execute(delete(AccountSecurityChallenge).where(AccountSecurityChallenge.expires_at <= utc_now()))
    db.execute(delete(AccountSession).where(AccountSession.expires_at <= utc_now()))
    db.commit()


def limit_attempts(db, key: str, maximum: int = 8):
    window = _rate_window()
    rate = AccountSecurityRate
    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(rate).values(key=key, window=window, attempts=1)
    count = db.scalar(statement.on_conflict_do_update(
        index_elements=[rate.key, rate.window], set_={"attempts": rate.attempts + 1},
        where=rate.attempts < maximum,
    ).returning(rate.attempts))
    db.commit()
    if count is None:
        raise HTTPException(429, "SECURITY_RATE_LIMIT")


def reset_attempts(db, key: str) -> None:
    db.execute(delete(AccountSecurityRate).where(AccountSecurityRate.key == key))
    db.commit()


# Verified against when a username does not exist, so both failures cost one bcrypt check.
_UNKNOWN_USER_HASH = get_password_hash(token_urlsafe(32))
LOGIN_ATTEMPTS_PER_ADDRESS = 100


def check_password_login(db, user, *, username: str, address: str, password: str, maximum: int) -> bool:
    """Verify a sign-in password, throttling guesses per address and per (username, address)."""
    limit_attempts(db, f"login-ip:{sha256(address.encode()).hexdigest()[:40]}", maximum=LOGIN_ATTEMPTS_PER_ADDRESS)
    key = f"login:{sha256(f'{username.casefold()}|{address}'.encode()).hexdigest()[:40]}"
    limit_attempts(db, key, maximum=maximum)
    known = user is not None and user.has_password
    valid = verify_password(password, user.hashed_password if known else _UNKNOWN_USER_HASH)
    if not known or not valid:
        return False
    reset_attempts(db, key)
    return True


def _authenticator_cipher():
    key = sha256(b"securithon:authenticator:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(urlsafe_b64encode(key))


def encrypt_authenticator(secret: str) -> str:
    return _authenticator_cipher().encrypt(secret.encode()).decode()


def decrypt_authenticator(secret: str) -> str:
    return _authenticator_cipher().decrypt(secret.encode()).decode()


def totp_counter(secret: str, code: str) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    try:
        return pyotp.TOTP(decrypt_authenticator(secret)).verify_and_get_timecode(code, valid_window=1)
    except (InvalidToken, pyotp.OTPVerificationError):
        return None


def consume_authenticator(db, user, code: str) -> bool:
    authenticator = db.get(AccountAuthenticator, user.id)
    if authenticator is None:
        return False
    counter = totp_counter(authenticator.encrypted_secret, code)
    if counter is None:
        return False
    return bool(db.execute(update(AccountAuthenticator).where(
        AccountAuthenticator.user_id == user.id,
        AccountAuthenticator.last_counter < counter,
    ).values(last_counter=counter)).rowcount)


def _recovery_digest(code: str) -> str:
    normalized = code.strip().lower().replace("-", "")
    return sha256(normalized.encode()).hexdigest()


def consume_recovery_code(db, user, code: str) -> bool:
    return bool(db.execute(delete(AccountRecoveryCode).where(
        AccountRecoveryCode.user_id == user.id,
        AccountRecoveryCode.digest == _recovery_digest(code),
    )).rowcount)


def replace_recovery_codes(db, user) -> list[str]:
    db.execute(delete(AccountRecoveryCode).where(AccountRecoveryCode.user_id == user.id))
    codes = []
    for _ in range(8):
        value = token_hex(12)
        code = "-".join(value[index:index + 6] for index in range(0, len(value), 6))
        codes.append(code)
        db.add(AccountRecoveryCode(digest=_recovery_digest(code), user_id=user.id))
    return codes


def method_for(db, user) -> str | None:
    if db.get(AccountAuthenticator, user.id) is not None:
        return "totp"
    return "email" if user.is_mfa_enabled else None


def has_admin_access(db, user) -> bool:
    """With enforcement on, only administrators whose sign-in asks for a second factor count."""
    return bool(user.is_superuser) and (not PLATFORM_CONFIG["enforce_2fa"] or method_for(db, user) is not None)


def require_admin(db, user) -> None:
    if not has_admin_access(db, user):
        raise HTTPException(403, "ADMIN_2FA_REQUIRED" if user.is_superuser else "Admin access required.")


def ask_for_second_factor(db, user, method: str) -> str:
    """Mail the sign-in code if that is the method. The answer says what the sign-in page should ask for."""
    if method == "totp":
        return "MFA_REQUIRED_TOTP"
    limit_attempts(db, f"email-login:{user.id}", maximum=3)
    return "MFA_REQUIRED" if issue_code(db, user, "login") else "MFA_REQUIRED_EMAIL_UNAVAILABLE"


def check_second_factor(db, user, method: str | None, code: str) -> None:
    limit_attempts(db, f"mfa-login:{user.id}")
    if method == "totp":
        accepted = consume_authenticator(db, user, code)
    else:
        accepted = consume_code(db, user, "login", code)
    if not accepted and not consume_recovery_code(db, user, code):
        raise HTTPException(400, "INVALID_MFA_CODE")


# An account without a password confirms sensitive actions by signing in with Google again.
_REAUTH = "google-reauth"


def record_reauthentication(db, user, session_id: str) -> None:
    issue_challenge(db, _REAUTH, "", user_id=user.id, session_id=session_id)


def recently_reauthenticated(db, user, session_id: str | None) -> bool:
    return bool(session_id) and db.scalar(select(AccountSecurityChallenge.id).where(
        AccountSecurityChallenge.purpose == _REAUTH,
        AccountSecurityChallenge.user_id == user.id,
        AccountSecurityChallenge.session_id == session_id,
        AccountSecurityChallenge.expires_at > utc_now(),
    ).limit(1)) is not None


def require_identity(db, user, password: str, session_id: str | None) -> None:
    """The password, or for an account without one a Google sign-in made minutes ago in this session."""
    if user.has_password:
        if not verify_password(password, user.hashed_password):
            raise HTTPException(400, "INCORRECT_CURRENT_PASSWORD")
    elif not recently_reauthenticated(db, user, session_id):
        raise HTTPException(400, "GOOGLE_REAUTH_REQUIRED")


def require_confirmation(db, user, password: str, code: str = "", *, session_id: str | None = None,
                         allow_recovery: bool = False):
    limit_attempts(db, f"confirm:{user.id}")
    require_identity(db, user, password, session_id)
    method = method_for(db, user)
    if method == "totp" and not consume_authenticator(db, user, code):
        if not allow_recovery or not consume_recovery_code(db, user, code):
            raise HTTPException(400, "AUTHENTICATOR_CODE_REQUIRED")
    if method == "email" and not consume_code(db, user, "security", code):
        if not allow_recovery or not consume_recovery_code(db, user, code):
            raise HTTPException(400, "SECURITY_EMAIL_CODE_REQUIRED")


def issue_challenge(db, purpose, value, *, user_id=None, session_id=None, lifetime=timedelta(minutes=5)):
    now = utc_now()
    db.execute(delete(AccountSecurityChallenge).where(AccountSecurityChallenge.expires_at <= now))
    challenge = AccountSecurityChallenge(
        id=token_urlsafe(32), purpose=purpose, value=value, user_id=user_id,
        session_id=session_id, expires_at=now + lifetime,
    )
    db.add(challenge)
    db.commit()
    return challenge.id


def read_challenge(db, challenge_id, purpose) -> str | None:
    """Look without using it up, for a challenge that allows more than one try."""
    return db.scalar(select(AccountSecurityChallenge.value).where(
        AccountSecurityChallenge.id == challenge_id,
        AccountSecurityChallenge.purpose == purpose,
        AccountSecurityChallenge.expires_at > utc_now(),
    ))


def consume_challenge(db, challenge_id, purpose, *, user_id=None, session_id=None):
    value = db.scalar(delete(AccountSecurityChallenge).where(
        AccountSecurityChallenge.id == challenge_id,
        AccountSecurityChallenge.purpose == purpose,
        AccountSecurityChallenge.user_id == user_id,
        AccountSecurityChallenge.session_id == session_id,
        AccountSecurityChallenge.expires_at > utc_now(),
    ).returning(AccountSecurityChallenge.value))
    db.commit()
    if value is None:
        raise HTTPException(400, "SECURITY_CHALLENGE_EXPIRED")
    return value
