"""
Securithon Lab application factory.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import json
import logging
import os

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.deps import SESSION_COOKIE
from app.api.v1.api import api_router
from app.api.v1.endpoints.admin.shared import PLATFORM_CONFIG, is_admin_session
from app.core.config import settings
from app.core.email import email_configured
from app.crud import user as user_crud
from app.db.migrations import run_db_migrations
from app.db.session import Base, SessionLocal, engine
from app.middleware.csrf import CSRFMiddleware, is_same_origin
from app.models.user import AIMentorQuota, ChallengeAttempt, User  # noqa: F401 - register models
from app.models.audit import AuditLog  # noqa: F401 - register audit_logs table
from app.services import platform_config, sign_in_log
from app.services.account_security import purge_expired_security_state
from app.services.lab_translation import run_translation_worker
from app.services.notifications import run_notification_worker
from app.services import log_feed
from app.web.pages import create_pages_router

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Signing in stays reachable, otherwise maintenance that survives a restart would lock admins out.
_MAINTENANCE_EXEMPT = {
    "/admin", "/api/v1/admin", "/api/v1/system", "/static", "/favicon.ico", "/api/v1/users/me",
    "/login", "/api/v1/auth/login", "/api/v1/auth/passkey", "/api/v1/auth/refresh", "/api/v1/auth/logout",
    "/api/v1/auth/google/start", "/api/v1/auth/google/callback", "/api/v1/auth/google/mfa", "/google/done",
}


def _create_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))
    templates.env.globals["url_static"] = lambda path: f"/static/{path}"
    return templates


def _purge_expired_security_events() -> None:
    with SessionLocal() as db:
        user_crud.purge_expired_security_events(db)
        purge_expired_security_state(db)
        sign_in_log.purge(db)


async def _run_security_event_cleanup() -> None:
    while True:
        try:
            await asyncio.to_thread(_purge_expired_security_events)
        except Exception:
            logger.exception("Could not purge expired account security events")
        await asyncio.sleep(24 * 60 * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.api.v1.endpoints import infrasec
    from app.core.sandbox import sandbox_manager

    if not email_configured():
        logger.warning("SMTP is not configured: new accounts are created without confirming their e-mail address.")
    run_db_migrations(engine)
    with SessionLocal() as db:
        platform_config.load(db)
    # Containers from a previous process are not in the registry, so nothing else would remove them.
    await asyncio.to_thread(sandbox_manager.reap_orphans)
    tasks = [
        asyncio.create_task(log_feed.log_generator(app.state.log_manager)),
        asyncio.create_task(_run_security_event_cleanup()),
    ]
    sandbox_manager.start_cleanup_worker()
    try:
        if "test.db" not in os.getenv("DATABASE_URL", ""):
            await infrasec.warm_cisa_kev_cache()
            tasks.append(asyncio.create_task(run_translation_worker(infrasec._cisa_kev_cache)))
            if infrasec._CISA_KEV_REFRESH_MODE == "weekly":
                tasks.append(asyncio.create_task(infrasec.run_cisa_kev_weekly_refresh_worker()))
        tasks.append(asyncio.create_task(run_notification_worker()))
        yield
    finally:
        for task in tasks:
            task.cancel()
        sandbox_manager.stop_cleanup_worker()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(sandbox_manager.cleanup_all)
        sandbox_manager.release_daemon()


def create_app() -> FastAPI:
    Base.metadata.create_all(bind=engine)

    app = FastAPI(
        title=settings.PROJECT_NAME,
        lifespan=lifespan,
        version=settings.VERSION,
        # /docs and /redoc need the description too, so all three exist only in development.
        openapi_url="/api/v1/openapi.json" if settings.DEV_MODE else None,
    )
    app.state.log_manager = log_feed.LogManager()

    app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
    app.add_middleware(CSRFMiddleware)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    @app.middleware("http")
    async def maintenance_middleware(request: Request, call_next):
        if PLATFORM_CONFIG.get("maintenance_mode"):
            path = request.url.path
            if not any(path.startswith(p) for p in _MAINTENANCE_EXEMPT):
                return HTMLResponse(
                    content=(
                        "<body style='background:#05070a;color:#f85149;display:flex;align-items:center;"
                        "justify-content:center;height:100vh;font-family:sans-serif;'>"
                        "<div style='text-align:center;border:1px solid #f85149;padding:40px;"
                        "border-radius:10px;background:rgba(248,81,73,0.05);'>"
                        "<h1 style='letter-spacing:2px;'>CORE_UNDER_MAINTENANCE</h1>"
                        "<p style='color:#8b949e;'>The platform is currently offline for system optimization.</p>"
                        "<div style='margin-top:20px;font-size:0.8rem;opacity:0.5;'>SEC_ERR: OCC_OFFLINE_LOCK</div>"
                        "</div></body>"
                    ),
                    status_code=503,
                )
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def refuse_invalid_request(request: Request, exc: RequestValidationError) -> Response:
        """The default answer repeats the submitted values: a password, or text that UTF-8 cannot carry."""
        errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
        return Response(json.dumps({"detail": errors}), status_code=422, media_type="application/json")

    app.include_router(api_router, prefix="/api/v1")
    app.include_router(create_pages_router(_create_templates()))

    @app.websocket("/ws/logs")
    async def websocket_logs(websocket: WebSocket):
        """Simulated telemetry for the admin panel."""
        log_manager: log_feed.LogManager = websocket.app.state.log_manager
        token = websocket.cookies.get(SESSION_COOKIE)
        # The HTTP middleware does not see WebSockets, so another site's page is refused here.
        if (not is_same_origin(websocket) or not await asyncio.to_thread(is_admin_session, token)
                or len(log_manager.active_connections) >= log_feed.MAX_READERS):
            await websocket.close(status.WS_1008_POLICY_VIOLATION)
            return
        await log_manager.connect(websocket)
        try:
            while await asyncio.to_thread(is_admin_session, token):
                with suppress(TimeoutError):
                    await asyncio.wait_for(websocket.receive_text(), log_feed.SESSION_CHECK_SECONDS)
            await websocket.close(status.WS_1008_POLICY_VIOLATION)
        except WebSocketDisconnect:
            pass
        finally:
            log_manager.disconnect(websocket)

    return app


app = create_app()
