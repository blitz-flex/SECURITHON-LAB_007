import asyncio
import hashlib
import json
import logging
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import settings
from app.core.email import send_email
from app.db.session import SessionLocal, utc_now
from app.models.user import AIMentorQuota, AccountNotification, NotificationCatalog, User

from app.services.support import purge_expired_archives

logger = logging.getLogger(__name__)
EMAIL_KEYS = {
    "security": "email_security",
    "labs": "email_labs",
    "rank": "email_rank",
    "quota": "email_ai_quota",
    "maintenance": "email_maintenance",
    "message": "email_messages",
}
MAX_DETAIL = AccountNotification.detail.type.length
DEFAULT_PREFERENCES = {
    "email_security": True,
    "email_labs": False,
    "email_rank": False,
    "email_ai_quota": False,
    "email_maintenance": False,
    "email_messages": True,
    "in_app_alerts": True,
}
SECURITY_ALERTS = frozenset({
    "password_changed", "password_reset", "email_changed", "mfa_enabled", "mfa_disabled",
    "authenticator_enabled", "authenticator_disabled", "recovery_codes_changed", "passkey_added",
    "passkey_removed", "google_linked", "google_unlinked",
})


def preferences(user):
    stored = json.loads(user.notification_preferences or "{}")
    return {key: bool(stored.get(key, default)) for key, default in DEFAULT_PREFERENCES.items()}


def _insert(db, model):
    return (postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert)(model)


def enqueue(db, user, kind, detail=None, *, dedupe=None):
    prefs = preferences(user)
    unread, email = prefs["in_app_alerts"], prefs[EMAIL_KEYS[kind]]
    if not (unread or email):
        return
    fields = dict(user_id=user.id, kind=kind, detail=detail, unread=unread, email_pending=email)
    if dedupe is None:
        db.add(AccountNotification(**fields))
    else:
        db.execute(_insert(db, AccountNotification).values(**fields, dedupe=dedupe).on_conflict_do_nothing(
            index_elements=["user_id", "dedupe"],
        ))


def warn_former_address(db, user, address):
    """Tell the replaced address about the change.

    This ignores the e-mail preferences: whoever took the account over could switch them off first.
    """
    db.add(AccountNotification(
        user_id=user.id, kind="security", detail="email_changed", recipient=address,
        unread=False, email_pending=True,
    ))


def apply_preferences(db, user, prefs):
    previous = preferences(user)
    user.notification_preferences = json.dumps(prefs)
    own = AccountNotification.user_id == user.id
    if previous["in_app_alerts"] and not prefs["in_app_alerts"]:
        db.execute(update(AccountNotification).where(own, AccountNotification.unread.is_(True)).values(unread=False))
    for kind, key in EMAIL_KEYS.items():
        if previous[key] and not prefs[key]:
            db.execute(update(AccountNotification).where(
                own, AccountNotification.kind == kind, AccountNotification.email_pending.is_(True),
                AccountNotification.recipient.is_(None),
            ).values(email_pending=False))


def notification_text(event, lang):
    from app.web.i18n import CATALOGS

    translations = CATALOGS["ka" if lang == "ka" else "en"]
    detail = translations["client"]["security_activity_events"].get(event.detail, "") if event.kind == "security" else event.detail
    destination = {
        "security": "/settings/security", "labs": "/appsec" if event.detail == "appsec" else "/arena",
        "rank": "/leaderboard", "quota": "/arena", "maintenance": "/dashboard",
        "message": f"/settings/support?ticket={(event.dedupe or '').partition(':')[2]}",
    }[event.kind]
    message_key = f"notice_{event.kind}_message"
    if event.kind == "labs" and event.detail == "infra":
        message_key = "notice_infra_labs_message"
    message = translations[message_key].replace("{detail}", detail or "")
    return {"id": event.id, "title": translations[f"notice_{event.kind}_title"], "message": message, "href": destination}


def former_address_text(user):
    from app.web.i18n import CATALOGS

    translations = CATALOGS["ka" if user.notification_language == "ka" else "en"]
    return {
        "title": translations["notice_security_title"],
        "message": translations["notice_email_replaced_message"].replace("{username}", user.username),
    }


def email_confirmation_letter(user):
    """The letter to a new address; {code} is filled in when the code is made."""
    from app.web.i18n import CATALOGS

    translations = CATALOGS["ka" if user.notification_language == "ka" else "en"]
    return translations["notice_email_confirm_message"].replace("{username}", user.username)


def sync_catalog(db, track, ids, *, notice_track=None):
    if not ids:
        return
    inserted = db.execute(_insert(db, NotificationCatalog).values(
        track=track, seen_ids=json.dumps(sorted(ids)),
    ).on_conflict_do_nothing(index_elements=["track"]))
    # The first snapshot is a baseline, not an announcement of old exercises.
    if inserted.rowcount:
        return
    catalog = db.scalar(select(NotificationCatalog).where(NotificationCatalog.track == track).with_for_update())
    seen = set(json.loads(catalog.seen_ids))
    new = ids - seen
    if not new:
        return
    catalog.seen_ids = json.dumps(sorted(seen | new))
    digest = hashlib.sha256("\n".join(sorted(new)).encode()).hexdigest()
    for user in db.scalars(select(User).where(User.is_active.is_(True))):
        enqueue(db, user, "labs", notice_track or track, dedupe=f"labs:{track}:{digest}")


def sync_quota_resets(db, now):
    week = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    previously_active = select(AIMentorQuota.user_id).where(
        AIMentorQuota.used_count > 0, AIMentorQuota.window_started_at >= week - timedelta(days=7),
        AIMentorQuota.window_started_at < week,
    )
    dedupe = f"quota:{week.date()}"
    already_queued = select(AccountNotification.user_id).where(AccountNotification.dedupe == dedupe)
    for user in db.scalars(select(User).where(
        User.is_active.is_(True), User.id.in_(previously_active), User.id.not_in(already_queued),
    )):
        enqueue(db, user, "quota", dedupe=dedupe)


def deliver_email(db, now):
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        return
    pending = AccountNotification
    ids = db.scalars(select(pending.id).where(
        pending.email_pending.is_(True), pending.email_after <= now,
    ).order_by(pending.email_after, pending.id).limit(20)).all()
    for event_id in ids:
        claimed = db.execute(update(pending).where(
            pending.id == event_id, pending.email_pending.is_(True), pending.email_after <= now,
        ).values(email_after=now + timedelta(minutes=5), email_attempts=pending.email_attempts + 1)).rowcount
        db.commit()
        if not claimed:
            continue
        event = db.get(pending, event_id)
        user = db.get(User, event.user_id) if event else None
        if not event or not event.email_pending:
            continue
        former = event.recipient
        if not user or not (former or (user.is_active and preferences(user)[EMAIL_KEYS[event.kind]])):
            event.email_pending = False
        else:
            text = former_address_text(user) if former else notification_text(event, user.notification_language)
            sent = send_email(former or user.email, f"Securithon Lab | {text['title']}", text["message"])
            if sent or event.email_attempts >= 5:
                event.email_pending = False
        db.commit()


def _tick():
    from app.api.v1.endpoints.infrasec import live_labs
    from app.services.challenge_metadata_service import local_labs

    now = utc_now()
    with SessionLocal() as db:
        purge_expired_archives(db, now)
        db.commit()
        sync_catalog(db, "appsec", {lab["id"] for lab in local_labs("appsec") if not lab.get("disabled")})
        sync_catalog(db, "infra", {lab["id"] for lab in local_labs("infra") if not lab.get("disabled")})
        sync_catalog(db, "infra-live", {lab["id"] for lab in live_labs()}, notice_track="infra")
        sync_quota_resets(db, now)
        db.commit()
        deliver_email(db, now)
        db.execute(delete(AccountNotification).where(AccountNotification.created_at < now - timedelta(days=30)))
        db.commit()


async def run_notification_worker():
    while True:
        try:
            await asyncio.to_thread(_tick)
        except Exception:
            logger.exception("Notification delivery cycle failed")
        await asyncio.sleep(60)
