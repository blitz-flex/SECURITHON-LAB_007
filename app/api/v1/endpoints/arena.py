"""
Arena Endpoint
Handles patch verification and XP reward calculation for all challenge categories.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import crud
from app.api import deps
from app.api.deps import get_db
from app.models.user import User
from app.services import challenge_attempt_service
from app.services.account_security import limit_attempts
from app.services.arena.types import MAX_CODE_LENGTH
from app.services.arena_service import ArenaService
from app.services.challenge_metadata_service import get_challenge_metadata, prerequisite
from app.services.plans import require_lab

router = APIRouter()
VERIFICATIONS_PER_WINDOW = 60


class PatchRequest(BaseModel):
    challenge_id: str
    code: str = Field(max_length=MAX_CODE_LENGTH)

class PatchResponse(BaseModel):
    success: bool
    message: str
    points: int = 0
    reward: int = 0                  # XP earned this solve (0 if already solved)

class OpenRequest(BaseModel):
    challenge_id: str

class OpenResponse(BaseModel):
    challenge_id: str
    last_successful_code: str | None = None

class ResetRequest(BaseModel):
    challenge_id: str
    difficulty: str = "medium"

class ResetResponse(BaseModel):
    points: int
    solved_labs: list[str] = []

def _check_access(user: User, challenge_id: str):
    metadata = get_challenge_metadata(challenge_id)
    if not metadata:
        return None
    require_lab(user, challenge_id)
    if not user.is_superuser:
        previous = prerequisite(challenge_id)
        solved = crud.user.get_solved_labs(user)
        if previous and previous not in solved and challenge_id not in solved:
            raise HTTPException(403, "Challenge locked. Complete the previous lab first.")
    return metadata


@router.post("/open", response_model=OpenResponse)
def open_challenge(
    request: OpenRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
) -> OpenResponse:
    """Prepare challenge attempt state for retrieving saved successful code."""
    metadata = _check_access(current_user, request.challenge_id)
    if metadata is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge not found")
    attempt = challenge_attempt_service.open_challenge(
        db,
        user_id=current_user.id,
        challenge_id=request.challenge_id,
    )
    return OpenResponse(
        challenge_id=request.challenge_id,
        last_successful_code=attempt.last_successful_code,
    )

@router.post("/verify", response_model=PatchResponse)
def verify_patch(
    request: PatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
) -> Any:
    """Verify a submitted patch and award XP if the vulnerability is resolved."""
    metadata = _check_access(current_user, request.challenge_id)
    if metadata is None:
        return PatchResponse(
            success=False,
            message="Unknown challenge. Verification failed closed.",
            points=current_user.points or 0,
        )

    limit_attempts(db, f"arena-verify:{current_user.id}", maximum=VERIFICATIONS_PER_WINDOW)
    success, message = ArenaService.verify_patch(request.challenge_id, request.code)
    points, reward = challenge_attempt_service.record_submission(
        db, current_user, request.challenge_id, request.code, metadata.difficulty, success,
    )
    return PatchResponse(success=success, message=message, points=points, reward=reward)


@router.post("/reset", response_model=ResetResponse)
async def reset_challenge(
    request: ResetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(deps.get_current_user),
) -> ResetResponse:
    """Return current progress; completed challenges are immutable after reward grant."""
    return ResetResponse(
        points=current_user.points or 0,
        solved_labs=crud.user.get_solved_labs(current_user),
    )
