"""Refuse state-changing requests that another site makes with the visitor's session cookie."""
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import HTTPConnection

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def is_same_origin(request: HTTPConnection) -> bool:
    """Browsers set these headers themselves, so a page on another site cannot fake them."""
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site in {"same-origin", "none"}
    # Sec-Fetch-Site is left out over plain HTTP. Without either header the client is not a browser.
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == request.headers.get("host")


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Another site cannot attach an Authorization header, only the cookie.
        uses_header = request.headers.get("authorization", "").lower().startswith("bearer ")
        if request.method in SAFE_METHODS or uses_header or is_same_origin(request):
            return await call_next(request)
        return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
