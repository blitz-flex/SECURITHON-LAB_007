"""
FastAPI Dependency Injection helpers.
Uses CRUDUser repository for user look-ups — no raw db.query() here.
"""
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer, SecurityScopes
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db, utc_now
from app.models.user import User
from app.services.lab_translation import translation_revision

reusable_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login/access-token")


def _report_language(response: Response, language: Annotated[str, Cookie()] = "en") -> str:
    response.headers.append("Vary", "Cookie")
    if language == "ka":
        response.headers["X-Translation-Revision"] = translation_revision()
    return language


ReportLanguage = Annotated[str, Depends(_report_language)]


# ── Current user ─────────────────────────────────────────────────────────────

def authenticate_token(
    db: Session,
    *,
    token: str,
    authenticate_value: str = "Bearer",
) -> tuple[User, list[str]]:
    """Decode a JWT and return the matching active user plus token scopes."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str | None = payload.get("sub")
        if username is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": authenticate_value},
            )
        token_scopes: list[str] = payload.get("scopes", [])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": authenticate_value},
        )

    from app.crud import user as user_crud  # local import avoids circular imports
    db_user = user_crud.get_by_username(db, username=username)
    if not db_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if payload.get("ver") != db_user.session_version:
        raise HTTPException(status_code=401, detail="Session expired")
    if not db_user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    return db_user, token_scopes


def get_current_user(
    request: Request,
    security_scopes: SecurityScopes,
    db: Session = Depends(get_db),
    token: str = Depends(reusable_oauth2),
) -> User:
    """
    Decode the JWT, resolve the user via the CRUD layer, enforce scope checks,
    and update activity metadata — all in one reusable dependency.
    """
    authenticate_value = (
        f'Bearer scope="{security_scopes.scope_str}"'
        if security_scopes.scopes
        else "Bearer"
    )

    from app.crud import user as user_crud  # local import avoids circular imports
    db_user, token_scopes = authenticate_token(
        db,
        token=token,
        authenticate_value=authenticate_value,
    )

    # ── Scope enforcement ────────────────────────────────────────────────────
    for scope in security_scopes.scopes:
        if scope == "admin" and db_user.is_superuser:
            continue
        if scope not in token_scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
                headers={"WWW-Authenticate": authenticate_value},
            )

    # ── Activity tracking via repository ─────────────────────────────────────
    from datetime import timedelta
    if db_user.last_active and utc_now() - db_user.last_active < timedelta(minutes=1):
        return db_user
    client_ip = request.client.host if request.client else "127.0.0.1"
    user_agent = request.headers.get("user-agent", "")
    db_user = user_crud.touch(db, db_user=db_user, ip=client_ip, user_agent=user_agent)

    return db_user
