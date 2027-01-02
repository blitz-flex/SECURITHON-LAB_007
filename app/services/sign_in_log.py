"""
Sign-ins that were refused, kept so that administrators can see somebody guessing.

A name that belongs to no account is not stored: people type their password into that field too.
"""
from datetime import timedelta

from sqlalchemy import delete, func, select

from app.db.session import utc_now
from app.models.user import FailedSignIn, User

RETENTION = timedelta(days=30)
MAX_ROWS = 20_000  # many addresses at once must not fill the disk either
GUESSING = 5  # refusals within a day that are more than a forgotten password
DAY = timedelta(days=1)


def record(db, user, reason: str, *, address: str, agent: str) -> None:
    db.add(FailedSignIn(user_id=user.id if user else None, reason=reason,
                        address=address[:64], user_agent=agent[:240]))
    db.commit()


def purge(db) -> None:
    db.execute(delete(FailedSignIn).where(FailedSignIn.occurred_at < utc_now() - RETENTION))
    oldest_kept = select(FailedSignIn.id).order_by(FailedSignIn.id.desc()).offset(MAX_ROWS).limit(1).scalar_subquery()
    db.execute(delete(FailedSignIn).where(FailedSignIn.id <= oldest_kept))
    db.commit()


def newest(db, limit: int) -> list[tuple[FailedSignIn, str | None]]:
    return db.execute(select(FailedSignIn, User.username).outerjoin(User, User.id == FailedSignIn.user_id)
                      .order_by(FailedSignIn.id.desc()).limit(limit)).all()


def count(db, *conditions) -> int:
    return db.scalar(select(func.count(FailedSignIn.id)).where(*conditions))


def last_day():
    return FailedSignIn.occurred_at >= utc_now() - DAY


def guessing(db) -> list[dict]:
    """Within a day: addresses that were refused again and again, and accounts tried from several of them."""
    times = func.count(FailedSignIn.id)
    last = func.max(FailedSignIn.occurred_at)
    addresses = func.count(FailedSignIn.address.distinct())
    by_address = db.execute(select(FailedSignIn.address, times, last).where(last_day())
                            .group_by(FailedSignIn.address).having(times >= GUESSING)).all()
    by_account = db.execute(select(User.username, times, last).join(User, User.id == FailedSignIn.user_id).where(last_day())
                            .group_by(User.id, User.username).having(times >= GUESSING, addresses > 1)).all()
    found = [{"address": address, "user": None, "count": n, "last": at} for address, n, at in by_address]
    found += [{"address": None, "user": name, "count": n, "last": at} for name, n, at in by_account]
    return sorted(found, key=lambda item: item["last"], reverse=True)
