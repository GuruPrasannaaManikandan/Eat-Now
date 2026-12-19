"""CampusEats AI backend: single FastAPI application combining the
Authentication/RBAC module and the Food Catalog & Inventory module."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.router import router as auth_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.database import Base, engine, get_db
from app.routers import canteen, food, inventory
from app.users.router import router as users_router

AUTO_CREATE_TABLES = os.getenv("AUTO_CREATE_TABLES", "false").lower() == "true"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)
    yield


def create_app() -> FastAPI:
    """Create and configure the CampusEats AI FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=os.getenv("APP_VERSION", "1.0.0"),
        description=(
            "CampusEats AI backend: authentication, user profiles and RBAC "
            "(Supabase Auth), plus multi-campus food catalog, opening hours and "
            "concurrency-safe inventory (PostgreSQL + SQLAlchemy 2.0)."
        ),
        debug=settings.app_debug,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    @app.get("/", tags=["Health"])
    def root() -> dict[str, str]:
        return {"service": settings.app_name, "docs": "/docs", "api_prefix": settings.api_v1_prefix}

    @app.get("/health", tags=["Health"], summary="Service health check")
    def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
        try:
            db.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database unreachable",
            ) from exc
        return {"status": "ok", "database": "connected"}

    prefix = settings.api_v1_prefix
    app.include_router(auth_router, prefix=prefix)
    app.include_router(users_router, prefix=prefix)
    app.include_router(canteen.router, prefix=prefix)
    app.include_router(food.router, prefix=prefix)
    app.include_router(inventory.router, prefix=prefix)

    return app


app = create_app()
