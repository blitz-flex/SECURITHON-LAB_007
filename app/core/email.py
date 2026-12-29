"""Single-use, purpose-bound email verification codes."""
import hmac
import secrets
import smtplib
import ssl
from datetime import timedelta
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

from app.core.config import settings
from app.db.session import utc_now
from app.models.user import User


def generate_otp(length: int = 6) -> str:
    """Generate a cryptographically secure 6-digit numeric OTP code."""
    return "".join([str(secrets.randbelow(10)) for _ in range(length)])


def send_email_otp(email_address: str, otp: str) -> bool:
    return send_email(
        email_address, "Securithon Lab Verification Code",
        f"Your verification code is: {otp}\nThis code is valid for 5 minutes.",
    )


def email_configured() -> bool:
    return bool(settings.SMTP_USER and settings.SMTP_PASSWORD)


def send_email(email_address: str, subject: str, body: str) -> bool:
    if not email_configured():
        return False

    try:
        message = MIMEText(body, "plain", "utf-8")
        message["Subject"] = Header(subject, "utf-8")
        message["From"] = formataddr((settings.SMTP_SENDER_NAME, settings.SMTP_USER))
        message["To"] = email_address

        context = ssl.create_default_context()
        if settings.SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10, context=context)
        else:
            server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10)
            server.starttls(context=context)

        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(settings.SMTP_USER, [email_address], message.as_string())
        server.quit()
        return True
    except (OSError, smtplib.SMTPException):
        return False


def code_digest(value: str) -> str:
    """Keyed, so a copy of the database is not enough to work a short code out."""
    return hmac.digest(settings.SECRET_KEY.encode(), value.encode(), "sha256").hex()


def _digest(user, purpose, code):
    return code_digest(f"{user.id}:{user.email}:{purpose}:{code}")


def issue_code(db, user, purpose: str, *, to: str | None = None, letter: str | None = None) -> bool:
    """Mail a new code to the account's address; `letter` replaces the standard text and has {code} in it."""
    code = generate_otp()
    address = to or user.email
    if not (send_email(address, "Securithon Lab Verification Code", letter.replace("{code}", code))
            if letter else send_email_otp(address, code)):
        return False
    user.sms_otp = _digest(user, purpose, code)
    user.otp_expires_at = utc_now() + timedelta(minutes=5)
    db.commit()
    return True


def consume_code(db, user, purpose: str, code: str) -> bool:
    """Only one transaction may consume the current email challenge."""
    if not user.sms_otp or not user.otp_expires_at or user.otp_expires_at <= utc_now():
        return False
    digest = user.sms_otp
    if not hmac.compare_digest(digest, _digest(user, purpose, code.strip())):
        return False
    return db.query(User).filter(User.id == user.id, User.sms_otp == digest).update(
        {User.sms_otp: None, User.otp_expires_at: None}, synchronize_session=False
    ) == 1
