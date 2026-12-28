from datetime import timedelta
from secrets import token_urlsafe

from sqlalchemy import delete, select

from app.db.session import utc_now
from app.models.user import AccountSession


def create_session(db, user, request):
    now = utc_now()
    db.execute(delete(AccountSession).where(AccountSession.expires_at <= now))
    session = AccountSession(
        id=token_urlsafe(32), user_id=user.id, version=user.session_version,
        user_agent=request.headers.get("user-agent", "")[:240],
        created_at=now, last_active=now, expires_at=now + timedelta(days=30),
    )
    db.add(session)
    return session


def active_sessions(user):
    return select(AccountSession).where(
        AccountSession.user_id == user.id,
        AccountSession.version == user.session_version,
        AccountSession.expires_at > utc_now(),
    )


def get_session(db, user, session_id):
    return db.scalar(active_sessions(user).where(AccountSession.id == session_id))


def revoke_all(db, user):
    user.session_version += 1
    db.execute(delete(AccountSession).where(AccountSession.user_id == user.id))
