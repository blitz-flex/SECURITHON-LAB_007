from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.api import deps
from app.db.session import utc_now
from app.models.user import SupportMessage, SupportTicket, User
from app.services.account_security import require_admin
from app.services.support import ARCHIVE_RETENTION, NOTICE

router = APIRouter()
CurrentUser = Annotated[User, Depends(deps.get_current_user)]
Database = Annotated[Session, Depends(deps.get_db)]
MessageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
PAGE_SIZE = 25


class Reply(BaseModel):
    body: MessageText


class NewTicket(Reply):
    subject: Subject


class TicketStatus(BaseModel):
    status: Literal["open", "resolved"]


def _scope(db: Session, statement, user: User, staff: bool):
    statement = statement.where(or_(
        SupportTicket.archived_at.is_(None), SupportTicket.archived_at > utc_now() - ARCHIVE_RETENTION,
    ))
    if staff:
        require_admin(db, user)
        return statement
    return statement.where(SupportTicket.user_id == user.id)


def _summary(ticket: SupportTicket):
    return {
        "id": ticket.id, "subject": ticket.subject, "status": "archived" if ticket.archived_at else ticket.status,
        "expires_at": (ticket.archived_at + ARCHIVE_RETENTION).isoformat() + "Z" if ticket.archived_at else None,
        "updated_at": ticket.updated_at.isoformat() + "Z",
    }


def _thread(ticket: SupportTicket):
    return {
        **_summary(ticket),
        "messages": [
            {"id": message.id, "body": message.body, "from_support": message.from_support,
             "created_at": message.created_at.isoformat() + "Z"}
            for message in ticket.messages
        ],
    }


@router.get("")
def list_tickets(response: Response, db: Database, user: CurrentUser, staff: bool = False,
                 before: Annotated[int | None, Query(gt=0)] = None, archived: bool = False):
    response.headers["Cache-Control"] = "private, no-store"
    query = _scope(db, select(SupportTicket), user, staff)
    if staff:
        query = query.where(SupportTicket.archived_at.is_not(None) if archived else SupportTicket.archived_at.is_(None))
        query = query.where(SupportTicket.status != NOTICE)  # nobody waits for an answer to it
    if before is not None:
        query = query.where(SupportTicket.id < before)
    tickets = db.scalars(query.order_by(SupportTicket.id.desc()).limit(PAGE_SIZE + 1)).all()
    page = tickets[:PAGE_SIZE]
    return {"tickets": [_summary(ticket) for ticket in page],
            "next": page[-1].id if len(tickets) > PAGE_SIZE else None}


@router.post("", status_code=201)
def create_ticket(data: NewTicket, db: Database, user: CurrentUser):
    ticket = SupportTicket(user_id=user.id, subject=data.subject, messages=[SupportMessage(body=data.body)])
    db.add(ticket)
    db.commit()
    return _thread(ticket)


@router.get("/pending-count")
def pending_count(response: Response, db: Database, user: CurrentUser):
    response.headers["Cache-Control"] = "private, no-store"
    query = _scope(db, select(func.count(SupportTicket.id)), user, staff=True)
    return {"count": db.scalar(query.where(SupportTicket.archived_at.is_(None), SupportTicket.status == "open"))}


@router.get("/{ticket_id}")
def get_ticket(ticket_id: int, response: Response, db: Database, user: CurrentUser, staff: bool = False):
    response.headers["Cache-Control"] = "private, no-store"
    ticket = db.scalar(_scope(db, select(SupportTicket), user, staff).where(SupportTicket.id == ticket_id))
    if ticket is None:
        raise HTTPException(404, "Request not found")
    return _thread(ticket)


@router.post("/{ticket_id}/messages", status_code=201)
def reply(ticket_id: int, data: Reply, db: Database, user: CurrentUser, staff: bool = False):
    query = _scope(db, update(SupportTicket), user, staff).where(SupportTicket.id == ticket_id)
    changed = db.execute(query.where(SupportTicket.archived_at.is_(None), SupportTicket.status != "resolved").values(
        status="answered" if staff else "open", updated_at=utc_now(),
    )).rowcount
    if not changed:
        existing = db.scalar(_scope(db, select(SupportTicket.id), user, staff).where(SupportTicket.id == ticket_id))
        if existing is None:
            raise HTTPException(404, "Request not found")
        raise HTTPException(409, "Request closed")
    db.add(SupportMessage(ticket_id=ticket_id, body=data.body, from_support=staff))
    db.commit()
    return _thread(db.get(SupportTicket, ticket_id))


@router.patch("/{ticket_id}")
def change_status(ticket_id: int, data: TicketStatus, db: Database, user: CurrentUser):
    query = _scope(db, update(SupportTicket), user, staff=True).where(
        SupportTicket.id == ticket_id, SupportTicket.archived_at.is_(None),
    )
    changed = db.execute(query.values(
        status=data.status, updated_at=utc_now(),
    )).rowcount
    if not changed:
        raise HTTPException(404, "Request not found")
    db.commit()
    return _thread(db.get(SupportTicket, ticket_id))


@router.post("/{ticket_id}/archive")
def archive_ticket(ticket_id: int, db: Database, user: CurrentUser):
    now = utc_now()
    query = _scope(db, update(SupportTicket), user, staff=True).where(
        SupportTicket.id == ticket_id, SupportTicket.archived_at.is_(None),
    )
    changed = db.execute(query.values(archived_at=now, updated_at=now)).rowcount
    if not changed:
        raise HTTPException(404, "Active request not found")
    db.commit()
    return _thread(db.get(SupportTicket, ticket_id))
