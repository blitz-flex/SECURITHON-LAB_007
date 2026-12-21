from datetime import datetime, timedelta

from sqlalchemy import select

from app.api.v1.endpoints.users import read_security_events
from app.models.user import UserSecurityEvent


def test_security_activity_shows_seven_and_purges_events_after_90_days(
    db, normal_user, admin_user, monkeypatch
):
    from starlette.responses import Response

    from app.crud import crud_user

    now = datetime(2026, 12, 22)
    monkeypatch.setattr(crud_user, "utc_now", lambda: now)
    student = normal_user["user"]
    other = admin_user["user"]
    cutoff = now - timedelta(days=90)
    expired = [
        UserSecurityEvent(user_id=student.id, action="signed_in", occurred_at=cutoff - timedelta(seconds=1)),
        UserSecurityEvent(user_id=other.id, action="signed_in", occurred_at=cutoff - timedelta(days=1)),
    ]
    boundary = UserSecurityEvent(user_id=student.id, action="password_changed", occurred_at=cutoff)
    recent = [
        UserSecurityEvent(user_id=student.id, action="signed_in", occurred_at=now - timedelta(days=day))
        for day in range(9)
    ]
    db.add_all([boundary, *recent, *expired])
    db.flush()

    response = Response()
    result = read_security_events(response, student, db)
    assert response.headers["Cache-Control"] == "private, no-store"
    assert [event.id for event in result] == [event.id for event in recent[:7]]
    assert read_security_events(Response(), other, db) == []

    crud_user.user.purge_expired_security_events(db)
    crud_user.user.purge_expired_security_events(db)
    remaining = set(db.scalars(select(UserSecurityEvent.id)).all())
    assert remaining == {event.id for event in [boundary, *recent]}


async def _record_cleanup_interval(delay):
    import asyncio

    assert delay == 24 * 60 * 60
    raise asyncio.CancelledError


def test_security_activity_cleanup_runs_before_daily_wait(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import pytest

    from app import main

    calls = []
    monkeypatch.setattr(main, "_purge_expired_security_events", lambda: calls.append("purged"))
    monkeypatch.setattr(main, "asyncio", SimpleNamespace(
        sleep=_record_cleanup_interval, to_thread=asyncio.to_thread,
    ))

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._run_security_event_cleanup())
    assert calls == ["purged"]
