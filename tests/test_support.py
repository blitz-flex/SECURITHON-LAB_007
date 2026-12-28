from app.core.security import create_access_token
from app.crud import user
from app.schemas.user import UserCreate


def test_support_conversation_is_private_and_staff_can_resolve(client, db, normal_user, admin_user):
    owner = normal_user["headers"]
    staff = admin_user["headers"]
    user.create(db, obj_in=UserCreate(
        username="other_member", email="other@example.com", password="TestPassword123!",
    ))
    outsider = {"Authorization": "Bearer " + create_access_token(subject="other_member")}
    root = "/api/v1/support"

    assert client.get(root).status_code == 401
    assert client.post(root, headers=owner, json={"subject": "   ", "body": "details"}).status_code == 422
    created = client.post(root, headers=owner, json={"subject": "Lab validation", "body": "The check stopped"})
    assert created.status_code == 201
    ticket = created.json()
    path = f"{root}/{ticket['id']}"
    assert ticket["status"] == "open"
    assert ticket["messages"][0]["from_support"] is False
    assert client.get(root, headers=outsider).json() == {"tickets": [], "next": None}
    assert client.get(path, headers=outsider).status_code == 404
    assert client.post(path + "/messages", headers=outsider, json={"body": "hello"}).status_code == 404
    assert client.get(root + "?staff=true", headers=outsider).status_code == 403
    assert client.post(path + "/messages?staff=true", headers=owner, json={"body": "hello"}).status_code == 403
    assert client.patch(path, headers=owner, json={"status": "resolved"}).status_code == 403
    assert client.get(root + "?staff=true", headers=staff).json()["tickets"][0]["id"] == ticket["id"]

    reply = client.post(path + "/messages?staff=true", headers=staff, json={"body": "We checked your request"})
    assert reply.status_code == 201
    assert reply.json()["status"] == "answered"
    assert client.get(path, headers=owner).json()["messages"][-1]["from_support"] is True
    follow_up = client.post(path + "/messages", headers=owner, json={"body": "It works now"})
    assert follow_up.json()["status"] == "open"
    assert client.patch(path, headers=staff, json={"status": "resolved"}).json()["status"] == "resolved"
    assert client.post(path + "/messages", headers=owner, json={"body": "One more thing"}).status_code == 409
    assert client.patch(path, headers=staff, json={"status": "open"}).json()["status"] == "open"


def test_support_archive_retention_and_pending_badge(client, db, normal_user, admin_user):
    from datetime import timedelta

    from sqlalchemy import select

    from app.db.session import utc_now
    from app.models.user import SupportMessage, SupportTicket
    from app.services.support import ARCHIVE_RETENTION, purge_expired_archives

    root = "/api/v1/support"
    owner = normal_user["headers"]
    staff = admin_user["headers"]
    created = client.post(root, headers=owner, json={"subject": "Archive test", "body": "A message"}).json()
    ticket_id = created["id"]
    path = f"{root}/{ticket_id}"
    assert client.get(root + "/pending-count", headers=owner).status_code == 403
    assert client.get(root + "/pending-count", headers=staff).json() == {"count": 1}
    assert client.post(path + "/archive", headers=owner).status_code == 403
    archived = client.post(path + "/archive", headers=staff)
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert archived.json()["expires_at"]
    assert client.get(root + "/pending-count", headers=staff).json() == {"count": 0}
    assert client.post(path + "/archive", headers=staff).status_code == 404
    assert client.get(root + "?staff=true", headers=staff).json()["tickets"] == []
    assert client.get(root + "?staff=true&archived=true", headers=staff).json()["tickets"][0]["id"] == ticket_id
    assert client.get(path, headers=owner).json()["status"] == "archived"
    assert client.post(path + "/messages", headers=owner, json={"body": "follow-up"}).status_code == 409
    assert client.patch(path, headers=staff, json={"status": "open"}).status_code == 404

    now = utc_now()
    ticket = db.get(SupportTicket, ticket_id)
    ticket.archived_at = now - ARCHIVE_RETENTION + timedelta(minutes=1)
    db.commit()
    purge_expired_archives(db, now)
    db.commit()
    assert client.get(path, headers=owner).status_code == 200
    ticket.archived_at = now - ARCHIVE_RETENTION
    db.commit()
    assert client.get(path, headers=owner).status_code == 404
    purge_expired_archives(db, now)
    db.commit()
    assert db.get(SupportTicket, ticket_id) is None
    assert db.scalar(select(SupportMessage).where(SupportMessage.ticket_id == ticket_id)) is None
