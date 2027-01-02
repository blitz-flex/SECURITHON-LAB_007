from datetime import timedelta

from sqlalchemy import delete, select

from app.models.user import SupportMessage, SupportTicket

ARCHIVE_RETENTION = timedelta(days=30)
NOTICE = "notice"  # begun by an administrator; a reply makes it an open request


def send_notice(db, users, subject: str, body: str) -> None:
    """Begin a conversation with each of them, and tell them about it."""
    from app.services.notifications import MAX_DETAIL, enqueue

    tickets = [SupportTicket(user_id=user.id, subject=subject, status=NOTICE,
                             messages=[SupportMessage(body=body, from_support=True)]) for user in users]
    db.add_all(tickets)
    db.flush()
    short = subject if len(subject) <= MAX_DETAIL else f"{subject[:MAX_DETAIL - 1]}…"
    for user, ticket in zip(users, tickets):
        enqueue(db, user, "message", short, dedupe=f"message:{ticket.id}")


def purge_expired_archives(db, now):
    expired = SupportTicket.archived_at <= now - ARCHIVE_RETENTION
    ids = select(SupportTicket.id).where(expired)
    db.execute(delete(SupportMessage).where(SupportMessage.ticket_id.in_(ids)))
    db.execute(delete(SupportTicket).where(expired))
