"""Middleware package for Securation Lab."""
from app.middleware.csrf import CSRFMiddleware

__all__ = ["CSRFMiddleware"]
