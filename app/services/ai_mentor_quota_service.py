import json
from datetime import datetime, timezone, timedelta

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.user import AIMentorQuota, User
from app.services.plans import PRO_MENTOR_LIMIT
from app.services.platform_config import PLATFORM_CONFIG


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _get_start_of_week(dt: datetime) -> datetime:
    dt = _as_aware_utc(dt)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=dt.weekday())


def _get_next_week_start(dt: datetime) -> datetime:
    return _get_start_of_week(dt) + timedelta(days=7)


def get_pro_limit() -> int:
    """Never fewer questions than without Pro. A mentor that is off for the platform is off for everybody."""
    common = PLATFORM_CONFIG["mentor_weekly_limit"]
    return max(common, PRO_MENTOR_LIMIT) if common else 0


def get_quota_limit(user: User | None = None) -> int:
    """Questions a week for each lab: the account's own limit if an administrator gave it one, otherwise that of its plan."""
    if user and user.mentor_limit is not None:
        return user.mentor_limit
    return get_pro_limit() if user and user.is_pro else PLATFORM_CONFIG["mentor_weekly_limit"]


def _for_db(value: datetime) -> datetime:
    """Store UTC without tzinfo for SQLite compatibility."""
    return _as_aware_utc(value).replace(tzinfo=None)


def get_quota(db: Session, *, user_id: int, challenge_id: str) -> AIMentorQuota | None:
    return (
        db.query(AIMentorQuota)
        .filter(AIMentorQuota.user_id == user_id, AIMentorQuota.challenge_id == challenge_id)
        .first()
    )


def get_or_create_quota(db: Session, *, user_id: int, challenge_id: str) -> AIMentorQuota:
    quota = get_quota(db, user_id=user_id, challenge_id=challenge_id)
    if quota:
        return quota

    now = _utcnow()
    start_of_week = _get_start_of_week(now)
    quota = AIMentorQuota(
        user_id=user_id,
        challenge_id=challenge_id,
        used_count=0,
        window_started_at=_for_db(start_of_week),
        created_at=_for_db(now),
        updated_at=_for_db(now),
    )
    db.add(quota)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        quota = (
            db.query(AIMentorQuota)
            .filter(AIMentorQuota.user_id == user_id, AIMentorQuota.challenge_id == challenge_id)
            .one()
        )
    return quota


def get_initial_quota_info(user: User, now: datetime | None = None) -> dict:
    now = now or _utcnow()
    limit = get_quota_limit(user)
    return {
        "used": 0,
        "limit": limit,
        "remaining": limit,
        "reset_at": _get_next_week_start(now),
    }


def get_quota_info(quota: AIMentorQuota, now: datetime | None = None) -> dict:
    now = now or _utcnow()
    limit = get_quota_limit(quota.user)
    start_of_window = _as_aware_utc(quota.window_started_at)
    if start_of_window < _get_start_of_week(now):
        return get_initial_quota_info(quota.user, now)
    reset_at = _get_next_week_start(start_of_window)
    used = max(0, quota.used_count or 0)
    remaining = max(0, limit - used)
    return {
        "used": used,
        "limit": limit,
        "remaining": remaining,
        "reset_at": reset_at,
    }


def has_quota_available(quota: AIMentorQuota) -> bool:
    return get_quota_info(quota)["remaining"] > 0


def used_this_week(db: Session, user_id: int) -> int:
    return db.scalar(select(func.coalesce(func.sum(AIMentorQuota.used_count), 0)).where(
        AIMentorQuota.user_id == user_id, AIMentorQuota.window_started_at >= _for_db(_get_start_of_week(_utcnow())),
    ))


def increment_quota_after_success(
    db: Session, quota_id: int, questions: list[dict], *, history_revision: int | None = None
) -> AIMentorQuota | None:
    """Claim one slot atomically, including when the request crosses a weekly reset."""
    now = _utcnow()
    start = _for_db(_get_start_of_week(now))
    expired = AIMentorQuota.window_started_at < start
    can_save = (
        select(User.id)
        .where(
            User.id == AIMentorQuota.user_id,
            User.mentor_history_enabled.is_(True),
            User.mentor_history_revision == history_revision,
        )
        .correlate(AIMentorQuota)
        .exists()
    )
    # Read by the update itself: an administrator may have changed it while the mentor was answering.
    limit = (
        select(func.coalesce(User.mentor_limit, case((User.is_pro, get_pro_limit()), else_=PLATFORM_CONFIG["mentor_weekly_limit"])))
        .where(User.id == AIMentorQuota.user_id).correlate(AIMentorQuota).scalar_subquery()
    )
    result = db.execute(
        update(AIMentorQuota)
        .where(AIMentorQuota.id == quota_id, limit > 0, or_(expired, AIMentorQuota.used_count < limit))
        .values(
            used_count=case((expired, 1), else_=AIMentorQuota.used_count + 1),
            window_started_at=start,
            updated_at=_for_db(now),
            chat_history=case((can_save, json.dumps(questions, ensure_ascii=False)), else_=AIMentorQuota.chat_history)
            if history_revision is not None else AIMentorQuota.chat_history,
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if not result.rowcount:
        return None
    return db.get(AIMentorQuota, quota_id, populate_existing=True)
