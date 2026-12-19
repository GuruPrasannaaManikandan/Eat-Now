"""FastAPI application factory for the CampusEats AI Authentication Service."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.router import router as auth_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.users.router import router as users_router


def create_app() -> FastAPI:
    """Create and configure the standalone Authentication FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Modular Authentication, Session Validation, User Profile, and RBAC "
            "service for CampusEats AI powered by FastAPI, Supabase Auth, and PostgreSQL."
        ),
        debug=settings.app_debug,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    @app.get("/health", tags=["Health"], summary="Service health check")
    def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "authentication"}

    app.include_router(auth_router, prefix=settings.api_v1_prefix)
    app.include_router(users_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
