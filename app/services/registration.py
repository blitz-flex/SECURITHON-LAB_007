"""
Self-service registration.

With mail delivery configured, an account is made only after the code sent to its address has been
entered. Until then the request is a short-lived challenge, which reserves neither username nor e-mail.
"""
import hmac
import json
from hashlib import sha256
from secrets import randbelow

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.core import email as mail
from app.core.security import get_password_hash
from app.crud import user as user_crud
from app.services import account_security as security
from app.services.platform_config import PLATFORM_CONFIG
from app.web.i18n import CATALOGS

PURPOSE = "register"
CODE_ATTEMPTS = 5
# Letters go to whatever address was typed, so limit what one mailbox gets and what one client sends.
LETTERS_PER_ADDRESS = 3
LETTERS_PER_CLIENT = 20
_TAKEN = "User with this username or email already exists."


def require_open() -> None:
    if not PLATFORM_CONFIG["allow_registration"]:
        raise HTTPException(403, "REGISTRATION_DISABLED")


def require_available(db, username: str, email: str) -> None:
    if username.casefold() == "admin":
        raise HTTPException(400, "Username unavailable")
    if user_crud.get_by_username_or_email(db, username=username, email=email):
        raise HTTPException(400, _TAKEN)


def create_account(db, *, username: str, email: str, full_name: str | None, hashed_password: str, **fields):
    require_available(db, username, email)
    try:
        # A newly registered account must not inherit a deleted account's legacy JWTs.
        return user_crud.add(db, username=username, email=email, full_name=full_name,
                             hashed_password=hashed_password, session_version=1 + randbelow(2**29), **fields)
    except IntegrityError as error:  # someone else took the name or address at the same moment
        db.rollback()
        raise HTTPException(400, _TAKEN) from error


def _digest(email: str, code: str) -> str:
    return mail.code_digest(f"{PURPOSE}:{email}:{code.strip()}")


def _key(kind: str, value: str) -> str:
    return f"{PURPOSE}-{kind}:{sha256(value.encode()).hexdigest()[:40]}"


def send_code(db, user_in, *, client: str, language: str) -> str:
    """Mail a code for the requested account and return the id that the code belongs to."""
    security.limit_attempts(db, _key("client", client), maximum=LETTERS_PER_CLIENT)
    security.limit_attempts(db, _key("to", user_in.email), maximum=LETTERS_PER_ADDRESS)
    code = mail.generate_otp()
    letter = CATALOGS[language]["notice_email_register_message"].replace("{username}", user_in.username)
    if not mail.send_email(user_in.email, "Securithon Lab Verification Code", letter.replace("{code}", code)):
        raise HTTPException(503, "SECURITY_EMAIL_UNAVAILABLE")
    return security.issue_challenge(db, PURPOSE, json.dumps({
        "username": user_in.username, "email": user_in.email, "full_name": user_in.full_name,
        "hashed_password": get_password_hash(user_in.password), "code": _digest(user_in.email, code),
    }))


def confirm(db, identifier: str, code: str):
    require_open()
    value = security.read_challenge(db, identifier, PURPOSE)
    if value is None:
        raise HTTPException(400, "SECURITY_CHALLENGE_EXPIRED")
    security.limit_attempts(db, f"{PURPOSE}-code:{identifier}", maximum=CODE_ATTEMPTS)
    pending = json.loads(value)
    if not hmac.compare_digest(pending.pop("code"), _digest(pending["email"], code)):
        raise HTTPException(400, "INVALID_EMAIL_CODE")
    security.consume_challenge(db, identifier, PURPOSE)  # one account per code
    return create_account(db, **pending)
