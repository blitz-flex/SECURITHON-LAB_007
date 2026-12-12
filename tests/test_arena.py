import pytest
from fastapi import status
from app.crud import user as user_crud

def test_submit_correct_patch_earns_xp(client, normal_user, db):
    # Verify user points before
    initial_points = normal_user["user"].points or 0
    
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))'
    }
    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is True
    assert data["points"] > initial_points
    
    # Verify persisted DB state after solved_labs is updated.
    db.expire_all()
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.points == data["points"]
    assert user_db.leaderboard_efficiency_count == 1
    assert user_db.leaderboard_clean_code_count == 1

def test_backend_solved_state_prevents_double_xp_after_client_storage_loss(client, normal_user, db):
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))',
        "already_solved": True,
    }

    first = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert first.status_code == status.HTTP_200_OK
    first_data = first.json()
    assert first_data["success"] is True
    assert first_data["reward"] > 0

    # Simulates logout/localStorage loss: client no longer knows the challenge was solved.
    payload["already_solved"] = False
    second = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert second.status_code == status.HTTP_200_OK
    second_data = second.json()
    assert second_data["success"] is True
    assert second_data["reward"] == 0
    assert second_data["points"] == first_data["points"]

    db.expire_all()
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.points == first_data["points"]


def test_successful_patch_is_returned_when_reopening_challenge(client, normal_user):
    fixed_code = 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))'
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": fixed_code,
    }

    solved = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert solved.status_code == status.HTTP_200_OK
    assert solved.json()["success"] is True

    reopened = client.post(
        "/api/v1/arena/open",
        json={"challenge_id": "APPSEC_NVD_001"},
        headers=normal_user["headers"],
    )
    assert reopened.status_code == status.HTTP_200_OK
    assert reopened.json()["last_successful_code"] == fixed_code


def test_client_controlled_difficulty_cannot_increase_reward(client, normal_user):
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))',
        "difficulty": "critical",
    }

    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is True
    assert data["reward"] == 50


def test_successful_reward_response_has_no_timer_fields(client, normal_user, db):
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))',
    }

    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is True
    assert data["reward"] == 50
    assert set(data) == {"success", "message", "points", "reward"}

    db.expire_all()
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.leaderboard_efficiency_total == 100
    assert user_db.leaderboard_efficiency_count == 1


def test_open_challenge_returns_saved_code_without_timer_fields(client, normal_user):
    fixed_code = 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))'
    solved = client.post(
        "/api/v1/arena/verify",
        json={
            "challenge_id": "APPSEC_NVD_001",
            "code": fixed_code,
        },
        headers=normal_user["headers"],
    )
    assert solved.status_code == status.HTTP_200_OK
    assert solved.json()["success"] is True

    opened = client.post(
        "/api/v1/arena/open",
        json={"challenge_id": "APPSEC_NVD_001"},
        headers=normal_user["headers"],
    )
    assert opened.status_code == status.HTTP_200_OK
    data = opened.json()
    assert data == {
        "challenge_id": "APPSEC_NVD_001",
        "last_successful_code": fixed_code,
    }


def test_reset_does_not_clear_completed_challenge_or_deduct_points(client, normal_user, db):
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))',
        "already_solved": False,
    }
    solved = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert solved.status_code == status.HTTP_200_OK
    solved_data = solved.json()
    assert solved_data["reward"] > 0

    reset = client.post(
        "/api/v1/arena/reset",
        json={"challenge_id": "APPSEC_NVD_001", "difficulty": "medium"},
        headers=normal_user["headers"],
    )
    assert reset.status_code == status.HTTP_200_OK
    reset_data = reset.json()
    assert reset_data["points"] == solved_data["points"]
    assert "APPSEC_NVD_001" in reset_data["solved_labs"]

    retry = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert retry.status_code == status.HTTP_200_OK
    assert retry.json()["reward"] == 0

def test_submit_incorrect_patch_no_xp(client, normal_user, db):
    initial_points = normal_user["user"].points or 0
    
    # Send an incorrect patch containing "HARDCODED_SECRET_VALUE"
    payload = {
        "challenge_id": "APPSEC_NVD_001",
        "code": "const secret = 'HARDCODED_SECRET_VALUE';"
    }
    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is False
    
    # Verify points did not change
    user_db = user_crud.get(db, normal_user["user"].id)
    assert user_db.points == initial_points

def test_submit_unauthenticated_fails(client):
    """Without auth, request should be rejected."""
    payload = {"challenge_id": "APPSEC_NVD_001", "code": 'cursor.execute("SELECT * FROM logs WHERE id = ?", (user_id,))'}
    response = client.post("/api/v1/arena/verify", json=payload)
    assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


def test_unknown_challenge_id_fails_closed(client, normal_user):
    payload = {"challenge_id": "UNKNOWN_1", "code": "secure = true"}
    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is False
    assert data["reward"] == 0
    assert "failed closed" in data["message"]


def test_forged_legacy_prefix_challenge_id_fails_closed(client, normal_user, db):
    payload = {"challenge_id": "LIVE_REAL_FORGED_1", "code": "safe"}
    response = client.post("/api/v1/arena/verify", json=payload, headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["success"] is False
    assert data["reward"] == 0
    assert data["points"] == (normal_user["user"].points or 0)
    assert "failed closed" in data["message"]

    db.expire_all()
    user_db = user_crud.get(db, normal_user["user"].id)
    assert "LIVE_REAL_FORGED_1" not in user_crud.get_solved_labs(user_db)

def test_secured_points_handling(client, normal_user):
    # Client cannot arbitrarily update points (i.e. /api/v1/users/me/points returns 404)
    # The client can only gain points by submitting patches through the verify endpoint.
    response = client.put(
        "/api/v1/users/me/points",
        json={"points": 99999},
        headers=normal_user["headers"]
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND

def test_live_real_threat_verification(client, normal_user, live_sql):
    # Test incorrect patch for SQLi live challenge
    payload_bad = {
        "challenge_id": live_sql,
        "code": "query = f\"SELECT * FROM users WHERE id = '{username}'\""
    }
    response_bad = client.post("/api/v1/arena/verify", json=payload_bad, headers=normal_user["headers"])
    assert response_bad.status_code == status.HTTP_200_OK
    assert response_bad.json()["success"] is False

    # Test correct parameterized patch for SQLi live challenge
    payload_good = {
        "challenge_id": live_sql,
        "code": "cursor.execute(\"SELECT * FROM users WHERE id = ?\", (username,))"
    }
    response_good = client.post("/api/v1/arena/verify", json=payload_good, headers=normal_user["headers"])
    assert response_good.status_code == status.HTTP_200_OK
    assert response_good.json()["success"] is True


def test_locked_challenge_access_denied_for_normal_user(client, normal_user):
    # APPSEC_NVD_002 is level 2; APPSEC_NVD_001 is level 1
    # Without solving APPSEC_NVD_001, APPSEC_NVD_002 is locked for normal users.
    response = client.post(
        "/api/v1/arena/open",
        json={"challenge_id": "APPSEC_NVD_002"},
        headers=normal_user["headers"]
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "locked" in response.json()["detail"].lower()


def test_level_1_challenge_unlocked_by_default(client, normal_user):
    # APPSEC_NVD_001 is level 1 (unlocked by default)
    response = client.post(
        "/api/v1/arena/open",
        json={"challenge_id": "APPSEC_NVD_001"},
        headers=normal_user["headers"]
    )
    assert response.status_code == status.HTTP_200_OK


def test_locked_verify_rejected_and_legacy_ids_not_rewarded(client, normal_user):
    headers = normal_user["headers"]
    result = client.post("/api/v1/arena/verify", headers=headers, json={
        "challenge_id": "APPSEC_NVD_002", "code": "{{ user.bio }}",
    })
    assert result.status_code == 403
    for cid in ["ID_0", "ID_45678", "LIVE_REAL_100"]:
        result = client.post("/api/v1/arena/verify", headers=headers, json={"challenge_id": cid, "code": "ok"})
        assert not result.json()["success"] and result.json()["points"] == 0


@pytest.fixture
def submission_engine(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.session import Base
    from app.models.user import User

    engine = create_engine(f"sqlite:///{tmp_path}/submissions.db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(username="student", email="student@example.com", hashed_password="unused"))
        db.commit()
    yield engine
    engine.dispose()


def test_submission_rolls_back_entire_reward(submission_engine, monkeypatch):
    from sqlalchemy.orm import Session
    from app.models.user import User
    from app.models.user import ChallengeAttempt
    from app.services.challenge_attempt_service import record_submission

    with Session(submission_engine) as db:
        user = db.query(User).one()
        with monkeypatch.context() as patch:
            def fail_after_flush(db):
                db.flush()
                raise RuntimeError("simulated write failure")

            patch.setattr(user_crud, "update_ranks", fail_after_flush)
            with pytest.raises(RuntimeError, match="write failure"):
                record_submission(db, user, "APPSEC_NVD_001", "saved", "easy", True)
        assert user.points == user.leaderboard_efficiency_count == 0
        assert not user_crud.get_solved_labs(user)
        assert db.query(ChallengeAttempt).count() == 0
        assert record_submission(db, user, "APPSEC_NVD_001", "saved", "easy", True) == (50, 50)


def test_concurrent_submissions_award_once(submission_engine):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import Session
    from app.models.user import User, ChallengeAttempt
    from app.services.challenge_attempt_service import record_submission

    gate = Barrier(4)

    def submit(index):
        with Session(submission_engine) as db:
            user = db.query(User).one()
            gate.wait(timeout=10)
            return record_submission(db, user, f"lab_{index % 2}", "saved", "easy", True)[1]

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(submit, range(4))) == [0, 0, 50, 50]
    with Session(submission_engine) as db:
        user = db.query(User).one()
        assert user.points == 100 and user.leaderboard_efficiency_count == 2
        assert set(user_crud.get_solved_labs(user)) == {"lab_0", "lab_1"}
        assert [a.attempts_count for a in db.query(ChallengeAttempt)] == [2, 2]


def test_efficiency_counts_failures_before_first_success(client, normal_user):
    headers = normal_user["headers"]
    payload = {"challenge_id": "APPSEC_NVD_001", "code": "invalid"}
    assert client.post("/api/v1/arena/verify", headers=headers, json=payload).json()["reward"] == 0
    payload["code"] = 'db.execute("SELECT name FROM users WHERE id = ?", (uid,))'
    for reward in [50, 0]:
        assert client.post("/api/v1/arena/verify", headers=headers, json=payload).json()["reward"] == reward
    me = client.get("/api/v1/users/leaderboard", headers=headers).json()["me"]
    stats = client.get("/api/v1/users/me/tactical-stats", headers=headers).json()
    assert me["efficiency"] == 85
    assert stats["skills"]["analysis"] == 0
    assert stats["points"] == me["total"] == 50
