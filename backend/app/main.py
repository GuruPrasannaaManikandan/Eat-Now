"""CampusEats AI — Food Catalog & Inventory FastAPI application."""

from contextlib import asynccontextmanager
import os

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import API_V1_PREFIX, Base, engine, get_db
from app.routers import canteen, food, inventory

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "CampusEats AI - Food Catalog & Inventory Service")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
RAW_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173")
CORS_ORIGINS = [origin.strip() for origin in RAW_ORIGINS.split(",") if origin.strip()]
AUTO_CREATE_TABLES = os.getenv("AUTO_CREATE_TABLES", "false").lower() == "true"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
        "Multi-campus food catalog, opening hours, canteen-owner dashboard, and "
        "concurrency-safe inventory module backed by PostgreSQL and SQLAlchemy 2.0. "
        "Authentication and order-management logic remain in their dedicated modules."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(canteen.router, prefix=API_V1_PREFIX)
app.include_router(food.router, prefix=API_V1_PREFIX)
app.include_router(inventory.router, prefix=API_V1_PREFIX)


@app.get("/", tags=["Health"])
def root() -> dict[str, str]:
    return {
        "service": APP_NAME,
        "version": APP_VERSION,
        "docs": "/docs",
        "api_prefix": API_V1_PREFIX,
    }


@app.get("/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unreachable: {exc}",
        ) from exc
    return {"status": "ok", "database": "connected"}
