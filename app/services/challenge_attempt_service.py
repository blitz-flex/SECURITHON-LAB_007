"""
Server-side challenge attempt state & telemetry.

Each ChallengeAttempt row tracks:
  - last_successful_code: the last passing patch submission.
  - is_success: True once the challenge has been passed at least once.
  - clean_code_score: static patch-quality score (0-100) from the winning submission.
  - time_to_solve_seconds: wall-clock seconds from first open to first pass (optional).
  - attempts_count: total validation calls (failures + final success) for efficiency scoring.
"""
from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import utc_now
from app.models.user import ChallengeAttempt


def open_challenge(db: Session, *, user_id: int, challenge_id: str) -> ChallengeAttempt:
    """Get or create the attempt row for this user/challenge pair."""
    attempt = (
        db.query(ChallengeAttempt)
        .filter(
            ChallengeAttempt.user_id == user_id,
            ChallengeAttempt.challenge_id == challenge_id,
        )
        .first()
    )
    if attempt:
        return attempt

    attempt = ChallengeAttempt(user_id=user_id, challenge_id=challenge_id)
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        attempt = (
            db.query(ChallengeAttempt)
            .filter(
                ChallengeAttempt.user_id == user_id,
                ChallengeAttempt.challenge_id == challenge_id,
            )
            .one()
        )
    db.refresh(attempt)
    return attempt


def record_submission(db: Session, user, challenge_id: str, code: str,
                      difficulty: str, success: bool) -> tuple[int, int]:
    """Serialize a user's submissions, including different labs, in one transaction."""
    import json
    from app.crud import user as users
    from app.models.user import User
    from app.services.arena_service import ArenaService

    try:
        # UPDATE acquires a write lock on SQLite too, where FOR UPDATE is ignored.
        db.query(User).filter_by(id=user.id).update({User.points: User.points}, synchronize_session=False)
        db.refresh(user)
        attempt = db.query(ChallengeAttempt).filter_by(
            user_id=user.id, challenge_id=challenge_id
        ).populate_existing().one_or_none()
        if attempt is None:
            attempt = ChallengeAttempt(user_id=user.id, challenge_id=challenge_id)
            db.add(attempt)
        attempt.attempts_count = (attempt.attempts_count or 0) + 1
        solved = set(users.get_solved_labs(user))
        reward = 0
        if success:
            if not attempt.is_success and challenge_id not in solved:
                reward = ArenaService.get_base_reward(difficulty)
                user.points = (user.points or 0) + reward
                attempt.clean_code_score = ArenaService.score_clean_code(code)
                if attempt.created_at:
                    attempt.time_to_solve_seconds = max(0, int((utc_now() - attempt.created_at).total_seconds()))
                users.record_leaderboard_metrics(
                    db, db_user=user, clean_code_score=attempt.clean_code_score,
                    efficiency_score=max(10, 100 - (attempt.attempts_count - 1) * 15),
                )
            attempt.is_success = True
            attempt.last_successful_code = code
            solved.add(challenge_id)
            user.solved_labs = json.dumps(sorted(solved))
        if reward:
            users.update_ranks(db)
        points = user.points or 0
        db.commit()
        return points, reward
    except Exception:
        db.rollback()
        raise
