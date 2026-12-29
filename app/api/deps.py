"""
FastAPI Dependency Injection helpers.
Uses CRUDUser repository for user look-ups — no raw db.query() here.
"""
from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer, SecurityScopes
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db, utc_now
from app.models.user import User
from app.services.account_security import limit_attempts
from app.services.lab_translation import translation_revision

SESSION_COOKIE = "access_token"
FEED_REQUESTS_PER_WINDOW = 120
_bearer_header = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login/access-token", auto_error=False)


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_session_id(request: Request) -> str | None:
    """Set once the current user has been resolved; older tokens have no session."""
    return getattr(request.state, "account_session_id", None)


def request_token(request: Request, header: str | None = Depends(_bearer_header)) -> str:
    """API clients send a Bearer header; the web pages only have the HttpOnly cookie."""
    token = header or request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    return token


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
    request: Request | None = None,
) -> tuple[User, list[str]]:
    """Decode a JWT and return the matching active user plus token scopes."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM],
                             options={"require": ["exp", "sub"]})
        username: str | None = payload.get("sub")
        if username is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": authenticate_value},
            )
        token_scopes: list[str] = payload.get("scopes", [])
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": authenticate_value},
        )

    from app.crud import user as user_crud  # local import avoids circular imports
    db_user = user_crud.get_by_username(db, username=username)
    if not db_user:
        raise HTTPException(status_code=401, detail="Session expired")
    if payload.get("ver") != db_user.session_version:
        raise HTTPException(status_code=401, detail="Session expired")
    if not db_user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    session_id = payload.get("sid")
    if session_id is not None:
        from app.services.account_sessions import ACTIVITY_WRITE_INTERVAL, get_session
        account_session = get_session(db, db_user, session_id)
        if account_session is None:
            raise HTTPException(status_code=401, detail="Session expired")
        if request is not None:
            request.state.account_session_id = account_session.id
            now = utc_now()
            if now - account_session.last_active >= ACTIVITY_WRITE_INTERVAL:
                account_session.last_active = now
                db.commit()
    return db_user, token_scopes


def get_current_user(
    request: Request,
    security_scopes: SecurityScopes,
    db: Session = Depends(get_db),
    token: str = Depends(request_token),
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
        request=request,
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
    if db_user.last_active and utc_now() - db_user.last_active < timedelta(minutes=1):
        return db_user
    client_ip = request.client.host if request.client else "127.0.0.1"
    user_agent = request.headers.get("user-agent", "")
    db_user = user_crud.touch(db, db_user=db_user, ip=client_ip, user_agent=user_agent)

    return db_user


def limited_reader(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> None:
    """For the exercise catalogs and live feeds: large answers, some with outside services behind them."""
    limit_attempts(db, f"feeds:{user.id}", maximum=FEED_REQUESTS_PER_WINDOW)
