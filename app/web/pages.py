from __future__ import annotations

import os
import re
from secrets import token_urlsafe

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.api import deps
from app.core.config import settings
from app.services import google_oidc
from app.services.account_security import require_admin
from app.web import landing
from app.web.i18n import CATALOGS
from app.db.session import SessionLocal, utc_now
from app.services.ai_mentor_quota_service import get_pro_limit, get_quota_limit
from app.services.plans import FREE_LABS, PRO_FULL_PRICE, PRO_PRICE


def _content_security_policy(request: Request, nonce: str) -> str:
    """Only scripts from this site or carrying this response's nonce may run."""
    host = request.headers.get("host", "")
    # Not every browser lets 'self' cover the terminal's WebSocket.
    sockets = f" ws://{host} wss://{host}" if re.fullmatch(r"[\w.-]+(:\d+)?", host, re.A) else ""
    return "; ".join((
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net",
        "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com",
        "img-src 'self' data: blob:",
        f"connect-src 'self'{sockets}",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ))


def _language(request: Request) -> str:
    return "ka" if request.cookies.get("language") == "ka" else "en"


def _render(templates: Jinja2Templates, template: str, request: Request, **ctx) -> HTMLResponse:
    lang = _language(request)
    nonce = token_urlsafe(16)
    return templates.TemplateResponse(request, template, {
        "version": settings.VERSION, "mentor_limit": get_quota_limit(),
        "lang": lang, "tr": CATALOGS[lang], "csp_nonce": nonce, **ctx,
    }, headers={"Cache-Control": "private, no-cache", "Vary": "Cookie",
                "Content-Security-Policy": _content_security_policy(request, nonce)})


def _request_bearer_token(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return request.cookies.get(deps.SESSION_COOKIE)


def _admin_page_guard(request: Request) -> HTMLResponse | RedirectResponse | None:
    token = _request_bearer_token(request)
    if not token:
        return RedirectResponse(url="/login", status_code=303)

    override_get_db = request.app.dependency_overrides.get(deps.get_db)
    db_source = override_get_db() if override_get_db else None
    db = next(db_source) if db_source else SessionLocal()
    try:
        user, _scopes = deps.authenticate_token(db, token=token)
        require_admin(db, user)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url="/login", status_code=303)
        if exc.detail == "ADMIN_2FA_REQUIRED":
            return RedirectResponse(url="/settings/security?reason=admin-2fa", status_code=303)
        return HTMLResponse("Admin access required.", status_code=403)
    finally:
        if db_source:
            try:
                next(db_source)
            except StopIteration:
                pass
        else:
            db.close()
    return None


def create_pages_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter()

    def render_admin(request: Request, active_admin_tab: str) -> HTMLResponse | RedirectResponse:
        denial = _admin_page_guard(request)
        if denial is not None:
            return denial
        return _render(templates, "pages/admin.html", request, active_page="admin", active_admin_tab=active_admin_tab)

    @router.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return _render(templates, "pages/index.html", request, labs=landing.summary(_language(request)), free=FREE_LABS,
                       pro={"price": PRO_PRICE, "full_price": PRO_FULL_PRICE, "mentor_limit": get_pro_limit()}, year=utc_now().year)

    @router.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        return _render(templates, "pages/login.html", request, google_enabled=google_oidc.configured())

    @router.get("/register", response_class=HTMLResponse)
    async def register_page(request: Request):
        return _render(templates, "pages/register.html", request, google_enabled=google_oidc.configured())

    @router.get("/google/done", response_class=HTMLResponse, include_in_schema=False)
    async def google_done_page(request: Request):
        """The end of the pop-up that confirms an account without a password."""
        return _render(templates, "pages/google_done.html", request)

    @router.get("/dashboard", response_class=HTMLResponse)
    async def dashboard_page(request: Request):
        return _render(templates, "pages/dashboard.html", request, active_page="dashboard")

    @router.get("/arena", response_class=HTMLResponse)
    async def arena_page(request: Request):
        return _render(
            templates,
            "pages/arena.html",
            request,
            active_page="arena",
            active_track="infrasec",
            terminal_configured=bool(os.getenv("DOCKER_HOST", "").strip()),
        )

    @router.get("/appsec", response_class=HTMLResponse)
    async def appsec_page(request: Request):
        return _render(
            templates,
            "pages/arena.html",
            request,
            active_page="arena",
            active_track="appsec",
            terminal_configured=bool(os.getenv("DOCKER_HOST", "").strip()),
        )

    @router.get("/leaderboard", response_class=HTMLResponse)
    async def leaderboard_page(request: Request):
        return _render(templates, "pages/leaderboard.html", request, active_page="leaderboard")

    @router.get("/archive", response_class=HTMLResponse)
    async def archive_page(request: Request):
        return _render(templates, "pages/archive.html", request, active_page="archive")

    @router.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        return RedirectResponse(url="/settings/profile", status_code=307)

    @router.get("/settings/profile", response_class=HTMLResponse)
    async def settings_profile_page(request: Request):
        return _render(templates, "pages/settings.html", request, active_page="settings", active_settings_tab="profile")

    @router.get("/settings/security", response_class=HTMLResponse)
    async def settings_security_page(request: Request):
        return _render(templates, "pages/settings.html", request, active_page="settings", active_settings_tab="security")

    @router.get("/settings/notifications", response_class=HTMLResponse)
    async def settings_notifications_page(request: Request):
        return _render(templates, "pages/settings.html", request, active_page="settings", active_settings_tab="notifications")

    @router.get("/settings/preferences", response_class=HTMLResponse)
    async def settings_preferences_page(request: Request):
        return _render(templates, "pages/settings.html", request, active_page="settings", active_settings_tab="preferences")

    @router.get("/settings/support", response_class=HTMLResponse)
    async def settings_support_page(request: Request):
        return _render(templates, "pages/settings.html", request, active_page="settings", active_settings_tab="support")

    @router.get("/settings/editor", include_in_schema=False)
    async def settings_editor_redirect():
        return RedirectResponse(url="/arena", status_code=307)

    @router.get("/settings/terminal", include_in_schema=False)
    @router.get("/settings/developer", response_class=HTMLResponse)
    async def settings_developer_page(request: Request):
        return RedirectResponse(url="/settings/profile", status_code=307)

    @router.get("/tracks", response_class=HTMLResponse)
    async def tracks_page(request: Request):
        return _render(templates, "pages/tracks.html", request, active_page="tracks")

    @router.get("/admin", response_class=HTMLResponse)
    async def admin_page(request: Request):
        return render_admin(request, "overview")

    @router.get("/admin/overview", response_class=HTMLResponse)
    async def admin_overview_page(request: Request):
        return render_admin(request, "overview")

    @router.get("/admin/fleet", response_class=HTMLResponse)
    async def admin_fleet_page(request: Request):
        return render_admin(request, "fleet")

    @router.get("/admin/intelligence", response_class=HTMLResponse)
    async def admin_intelligence_page(request: Request):
        return render_admin(request, "intelligence")

    @router.get("/admin/aimentor", response_class=HTMLResponse)
    async def admin_aimentor_page(request: Request):
        return render_admin(request, "aimentor")

    @router.get("/admin/infra", response_class=HTMLResponse)
    async def admin_infra_page(request: Request):
        return render_admin(request, "infra")

    @router.get("/admin/curriculum", response_class=HTMLResponse)
    async def admin_curriculum_page(request: Request):
        return render_admin(request, "curriculum")

    @router.get("/admin/logs", response_class=HTMLResponse)
    async def admin_logs_page(request: Request):
        return render_admin(request, "logs")

    @router.get("/admin/settings", response_class=HTMLResponse)
    async def admin_settings_page(request: Request):
        return render_admin(request, "settings")

    @router.get("/health")
    async def health_check() -> dict:
        return {"status": "ok"}

    return router
