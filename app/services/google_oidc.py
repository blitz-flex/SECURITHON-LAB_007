"""
Google sign-in: the OpenID Connect authorization code flow with PKCE.

Only this module talks to Google, and it hands on the claims of an ID token only after every check.
"""
import base64
import hashlib
import hmac
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import settings

# Published at https://accounts.google.com/.well-known/openid-configuration
AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")

_keys = jwt.PyJWKClient(JWKS_URI, timeout=10)


class GoogleError(Exception):
    """The sign-in cannot be completed or trusted. The message is for the server log."""


class UnverifiedEmail(GoogleError):
    pass


def configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def authorization_url(*, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                      login_hint: str | None = None) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=")
    query = {
        "client_id": settings.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": challenge.decode(), "code_challenge_method": "S256", "prompt": "select_account",
    }
    if login_hint:
        query["login_hint"] = login_hint
    return f"{AUTHORIZATION_ENDPOINT}?{urlencode(query)}"


def fetch_id_token(*, code: str, redirect_uri: str, code_verifier: str) -> str:
    try:
        response = httpx.post(TOKEN_ENDPOINT, timeout=10, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "code_verifier": code_verifier,
        })
        response.raise_for_status()
        return response.json()["id_token"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise GoogleError(f"the code exchange failed ({type(error).__name__})") from error


def _signing_key(id_token: str):
    return _keys.get_signing_key_from_jwt(id_token).key


def verify_id_token(id_token: str, *, nonce: str) -> dict:
    """Check signature, issuer, audience, expiry, nonce and that Google verified the e-mail."""
    try:
        claims = jwt.decode(
            id_token, _signing_key(id_token), algorithms=["RS256"], audience=settings.GOOGLE_CLIENT_ID,
            issuer=ISSUERS, leeway=60, options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
        )
    except jwt.PyJWTError as error:
        raise GoogleError(f"the ID token was refused ({type(error).__name__})") from error
    if not hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode()):
        raise GoogleError("the ID token belongs to another request (nonce)")
    if claims.get("azp", settings.GOOGLE_CLIENT_ID) != settings.GOOGLE_CLIENT_ID:
        raise GoogleError("the ID token was issued to another client (azp)")
    # Google documents this claim as a boolean and shows it as a string in an example.
    if claims.get("email_verified") not in (True, "true") or not claims.get("email"):
        raise UnverifiedEmail("Google has not verified the e-mail address")
    return claims
