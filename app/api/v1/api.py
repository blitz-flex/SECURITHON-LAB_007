from fastapi import APIRouter, Depends
from app.api.deps import limited_reader
from app.api.v1.endpoints import account_security, ai, appsec, appsec_intel, arena, auth, google, infrasec, lab, support, system, terminal, users
from app.api.v1.endpoints.admin import router as admin_router

api_router = APIRouter()
signed_in = [Depends(limited_reader)]
api_router.include_router(auth.router,      prefix="/auth",         tags=["auth"])
api_router.include_router(google.router,    prefix="/auth/google",  tags=["auth"])
api_router.include_router(users.router,     prefix="/users",        tags=["users"])
api_router.include_router(system.router,    prefix="/system",       tags=["system"])
api_router.include_router(arena.router,     prefix="/arena",        tags=["arena"])
api_router.include_router(infrasec.router,  prefix="/infrasec",     tags=["infrasec"], dependencies=signed_in)
api_router.include_router(appsec.router,    prefix="/appsec",       tags=["appsec"], dependencies=signed_in)
api_router.include_router(appsec_intel.router, prefix="/appsec/intel", tags=["appsec-intel"], dependencies=signed_in)
api_router.include_router(admin_router,     prefix="/admin",        tags=["admin"])
api_router.include_router(terminal.router,  prefix="/terminal",     tags=["terminal"])
api_router.include_router(lab.router,       prefix="/lab",          tags=["lab"])
api_router.include_router(ai.router,        prefix="/ai",           tags=["ai"])

api_router.include_router(account_security.router, prefix="/users/me/security", tags=["security"])
api_router.include_router(account_security.passkey_login_router, prefix="/auth/passkey", tags=["auth"])
api_router.include_router(support.router, prefix="/support", tags=["support"])
