from datetime import timedelta

from sqlalchemy import delete, select

from app.models.user import SupportMessage, SupportTicket

ARCHIVE_RETENTION = timedelta(days=30)


def purge_expired_archives(db, now):
    expired = SupportTicket.archived_at <= now - ARCHIVE_RETENTION
    ids = select(SupportTicket.id).where(expired)
    db.execute(delete(SupportMessage).where(SupportMessage.ticket_id.in_(ids)))
    db.execute(delete(SupportTicket).where(expired))
