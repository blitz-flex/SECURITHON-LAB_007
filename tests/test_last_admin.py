"""The platform always keeps an active administrator, or nobody could give the role back."""
import threading

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.v1.endpoints.admin.users import ActionRequest, user_action
from app.core.security import create_access_token
from app.db.session import SessionLocal
from app.main import app
from app.models.user import User


@pytest.fixture
def administrators():
    """Two saved administrators: a refused change rolls back, which the shared test transaction would not survive."""
    with SessionLocal() as db:
        assert not db.query(User).filter_by(is_superuser=True).count()
        accounts = [User(username=name, email=f"{name}@example.com", hashed_password="-", is_superuser=True, is_active=True)
                    for name in ("first-admin", "second-admin")]
        db.add_all(accounts)
        db.commit()
        ids = [account.id for account in accounts]
    yield ids
    with SessionLocal() as db:
        for user_id in ids:
            db.delete(db.get(User, user_id))
        db.commit()


def state(user_id: int) -> tuple:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return user.is_superuser, user.is_active, user.session_version


def act(user_id: int, action: str, name: str = "first-admin"):
    headers = {"Authorization": f"Bearer {create_access_token(name)}"}
    return TestClient(app).post(f"/api/v1/admin/users/{user_id}/action", headers=headers, json={"action": action})


@pytest.mark.parametrize("action", ["demote", "ban"])
def test_the_only_administrator_stays(administrators, action):
    first, second = administrators
    assert act(second, action).status_code == 200
    before = state(first)
    refused = act(first, action)
    assert (refused.status_code, refused.json()["detail"]) == (409, "LAST_ADMIN")
    assert state(first) == before
    assert act(second, "reset_xp").status_code == 200  # still signed in and in charge


def test_an_administrator_may_step_down_while_another_remains(administrators):
    first, second = administrators
    assert act(first, "demote").json()["is_superuser"] is False
    assert state(second)[:2] == (True, True)


def test_two_administrators_cannot_demote_each_other_at_once(administrators):
    first, second = administrators
    results = []

    def demote_first():
        with SessionLocal() as db:
            try:
                user_action(first, ActionRequest(action="demote"), db, db.get(User, second))
                results.append("done")
            except HTTPException as exc:
                results.append(exc.detail)

    with SessionLocal() as db:
        db.get(User, second).is_superuser = False
        db.flush()  # the first request is between its change and its commit
        other = threading.Thread(target=demote_first)
        other.start()
        other.join(0.3)
        assert other.is_alive()
        db.commit()
    other.join(10)
    assert results == ["LAST_ADMIN"]
    assert state(first)[0] is True
