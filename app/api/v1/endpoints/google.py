"""
Sign in and sign up with Google.

A flow is remembered on the server and tied to the browser that started it, so an answer from
Google is accepted once, only there, and only for what was asked.
"""
import hmac
import json
import logging
import re
from datetime import timedelta
from secrets import randbelow, token_urlsafe
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas
from app.api import deps
from app.api.v1.endpoints.auth import note_refusal, require_second_factor, start_account_session
from app.core.config import settings
from app.core.security import NO_PASSWORD
from app.crud import user as user_crud
from app.db.session import get_db
from app.models.user import User
from app.services import account_security as security, google_oidc, registration
from app.services.platform_config import PLATFORM_CONFIG

router = APIRouter()
logger = logging.getLogger(__name__)

FLOW_COOKIE = "google_flow"
_COOKIE_PATH = "/api/v1/auth/google"
_LIFETIME = timedelta(minutes=10)
# What the one cookie can point at: a request on its way to Google, or what is left to do afterwards.
_FLOW, _MFA, _SIGNUP = "google-flow", "google-mfa", "google-signup"
_RETURN_PAGES = {"signin": "/login", "link": "/settings/security", "reauth": "/google/done"}


def _redirect_uri(request: Request) -> str:
    return settings.GOOGLE_REDIRECT_URI or str(request.url_for("google_callback"))


def _remember(response: Response, identifier: str) -> None:
    response.set_cookie(FLOW_COOKIE, identifier, max_age=int(_LIFETIME.total_seconds()), path=_COOKIE_PATH,
                        httponly=True, samesite="lax", secure=settings.COOKIE_SECURE)


def _forget(response: Response) -> None:
    response.delete_cookie(FLOW_COOKIE, path=_COOKIE_PATH)


def begin_flow(db, request: Request, response: Response, intent: str, *, user: User | None = None,
               session_id: str | None = None, login_hint: str | None = None) -> str:
    """Remember what this browser is about to ask Google for, and return the address to send it to."""
    state, nonce, verifier = token_urlsafe(32), token_urlsafe(32), token_urlsafe(64)
    _remember(response, security.issue_challenge(db, _FLOW, json.dumps({
        "intent": intent, "state": state, "nonce": nonce, "verifier": verifier,
        "user_id": user.id if user else None, "session_id": session_id,
    }), lifetime=_LIFETIME))
    return google_oidc.authorization_url(redirect_uri=_redirect_uri(request), state=state, nonce=nonce,
                                         code_verifier=verifier, login_hint=login_hint)


def _back(intent: str, result: str, *, pending: str | None = None) -> RedirectResponse:
    """Send the browser to a page of ours, which words the result. The code from Google is not kept."""
    response = RedirectResponse(f"{_RETURN_PAGES[intent]}?google={quote(result, safe='')}", status_code=303)
    if pending:
        _remember(response, pending)
    else:
        _forget(response)
    return response


def _pending(db, request: Request, purpose: str) -> tuple[str, dict]:
    identifier = request.cookies.get(FLOW_COOKIE, "")
    value = security.read_challenge(db, identifier, purpose)
    if value is None:
        raise HTTPException(400, "GOOGLE_SIGN_IN_EXPIRED")
    return identifier, json.loads(value)


@router.get("/start", name="google_start", status_code=303, response_class=RedirectResponse)
def start(request: Request, db: Session = Depends(get_db)):
    if not google_oidc.configured():
        raise HTTPException(404, "GOOGLE_UNAVAILABLE")
    try:
        security.limit_attempts(db, f"google-start:{deps.client_address(request)}", maximum=100)
    except HTTPException as refusal:
        return _back("signin", refusal.detail)
    response = RedirectResponse("/login", status_code=303)
    response.headers["location"] = begin_flow(db, request, response, "signin")  # also sets the flow cookie
    return response


@router.get("/callback", name="google_callback", status_code=303, response_class=RedirectResponse)
def callback(request: Request, db: Session = Depends(get_db), state: str = "", code: str = "", error: str = ""):
    """Where Google sends the browser back to."""
    identifier = request.cookies.get(FLOW_COOKIE, "")
    saved = security.read_challenge(db, identifier, _FLOW)
    if saved is None:
        return _back("signin", "GOOGLE_SIGN_IN_EXPIRED")
    flow = json.loads(saved)
    intent = flow["intent"]
    # Without the state this request did not come from the answer to our own question.
    if not hmac.compare_digest(state.encode(), flow["state"].encode()):
        return _back(intent, "GOOGLE_SIGN_IN_FAILED")
    try:
        security.consume_challenge(db, identifier, _FLOW)  # one answer per question
        if error:
            return _back(intent, "GOOGLE_CANCELLED")
        claims = google_oidc.verify_id_token(google_oidc.fetch_id_token(
            code=code, redirect_uri=_redirect_uri(request), code_verifier=flow["verifier"],
        ), nonce=flow["nonce"])
        if intent == "signin":
            return _sign_in(db, request, claims)
        return _for_signed_in_user(db, request, flow, claims)
    except google_oidc.UnverifiedEmail:
        return _back(intent, "GOOGLE_EMAIL_UNVERIFIED")
    except google_oidc.GoogleError as failure:
        logger.warning("Google sign-in failed: %s", failure)
        return _back(intent, "GOOGLE_SIGN_IN_FAILED")
    except HTTPException as refusal:
        return _back(intent, refusal.detail)


def _sign_in(db, request: Request, claims: dict) -> RedirectResponse:
    """The same conditions as with a password: an active account, its second factor, open registration."""
    user = db.scalar(select(User).where(User.google_sub == claims["sub"]))
    if user is None:
        # Never attach Google to an account because the addresses match; its owner does that signed in.
        if db.scalar(select(User.id).where(func.lower(User.email) == claims["email"].lower())):
            return _back("signin", "GOOGLE_ACCOUNT_EXISTS")
        registration.require_open()
        return _continue_signup(db, claims)
    if not user.is_active:
        note_refusal(db, request, user, "blocked")
        return _back("signin", "ACCOUNT_INACTIVE")
    method = security.method_for(db, user)
    if method:
        ask = security.ask_for_second_factor(db, user, method)
        return _back("signin", ask, pending=security.issue_challenge(db, _MFA, json.dumps(
            {"user_id": user.id, "sub": user.google_sub, "version": user.session_version},
        ), lifetime=_LIFETIME))
    response = _back("signin", "ok")
    start_account_session(db, request, response, user)
    return response


def _continue_signup(db, claims: dict) -> RedirectResponse:
    pending = security.issue_challenge(db, _SIGNUP, json.dumps(
        {"sub": claims["sub"], "email": claims["email"], "name": str(claims.get("name") or "")[:100]},
    ), lifetime=_LIFETIME)
    response = RedirectResponse("/register?google=1", status_code=303)
    _remember(response, pending)
    return response


def _for_signed_in_user(db, request: Request, flow: dict, claims: dict) -> RedirectResponse:
    """Connect Google, or confirm it is still the same person, in the session that asked."""
    intent = flow["intent"]
    try:
        user, _ = deps.authenticate_token(db, token=request.cookies.get(deps.SESSION_COOKIE, ""), request=request)
    except HTTPException:
        return _back(intent, "SECURITY_SIGN_IN_AGAIN")
    if user.id != flow["user_id"] or deps.current_session_id(request) != flow["session_id"]:
        return _back(intent, "SECURITY_SIGN_IN_AGAIN")
    if intent == "reauth":
        if claims["sub"] != user.google_sub:
            return _back(intent, "GOOGLE_REAUTH_MISMATCH")
        security.record_reauthentication(db, user, flow["session_id"])
        return _back(intent, "ok")
    if user.google_sub:
        return _back(intent, "GOOGLE_ALREADY_CONNECTED")
    if db.scalar(select(User.id).where(User.google_sub == claims["sub"])):
        return _back(intent, "GOOGLE_ALREADY_LINKED")
    user.google_sub = claims["sub"]
    user_crud.record_security_event(db, user, "google_linked")
    try:
        db.commit()
    except IntegrityError:  # another account connected it at the same moment
        db.rollback()
        return _back(intent, "GOOGLE_ALREADY_LINKED")
    return _back(intent, "ok")


@router.post("/mfa", response_model=schemas.token.Token, response_model_exclude_none=True)
def second_factor(data: schemas.user.SecondFactor, request: Request, response: Response,
                  db: Session = Depends(get_db)):
    """Finish a Google sign-in to an account protected by 2FA."""
    identifier, pending = _pending(db, request, _MFA)
    user = db.get(User, pending["user_id"])
    if (not user or not user.is_active or user.google_sub != pending["sub"]
            or user.session_version != pending["version"]):
        raise HTTPException(400, "GOOGLE_SIGN_IN_EXPIRED")
    method = security.method_for(db, user)
    if method:
        require_second_factor(db, request, user, method, data.code)
    security.consume_challenge(db, identifier, _MFA)
    issued = start_account_session(db, request, response, user)
    _forget(response)
    del issued["access_token"]  # the pages use the HttpOnly cookie
    return issued


def _suggested_username(db, email: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9_-]", "", email.split("@")[0])[:24]
    if len(base) < 3:
        base = f"{base}user"
    candidate = base
    while candidate.casefold() == "admin" or user_crud.get_by_username(db, username=candidate):
        candidate = f"{base}{randbelow(10000)}"
    return candidate


@router.get("/signup")
def signup_details(request: Request, db: Session = Depends(get_db)):
    """What Google told us, for the step where a new user picks a name."""
    _, pending = _pending(db, request, _SIGNUP)
    return JSONResponse({"email": pending["email"], "full_name": pending["name"],
                         "username": _suggested_username(db, pending["email"])},
                        headers={"Cache-Control": "private, no-store"})


@router.post("/register", response_model=schemas.token.Token, response_model_exclude_none=True)
def register_with_google(data: schemas.user.GoogleRegistration, request: Request, response: Response,
                         db: Session = Depends(get_db)):
    """Create the account for a Google address and sign in to it."""
    identifier, pending = _pending(db, request, _SIGNUP)
    registration.require_open()
    registration.require_available(db, data.username, pending["email"])
    security.consume_challenge(db, identifier, _SIGNUP)
    # A name left empty on purpose stays empty; one not sent at all is taken from Google.
    full_name = data.full_name if "full_name" in data.model_fields_set else pending["name"] or None
    user = registration.create_account(
        db, username=data.username, email=pending["email"], full_name=full_name,
        hashed_password=NO_PASSWORD, google_sub=pending["sub"],
    )
    issued = start_account_session(db, request, response, user)
    _forget(response)
    del issued["access_token"]
    return issued
