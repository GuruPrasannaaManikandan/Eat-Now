"""CampusEats AI — Central database configuration.

Follows the integration lead's contract: exposes ``Base``, ``engine``,
``SessionLocal``, and ``get_db`` backed by PostgreSQL (via ``DATABASE_URL``).
"""

from collections.abc import Generator
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

DEFAULT_DATABASE_URL = (
    "postgresql+psycopg2://postgres:postgres@localhost:5432/campuseats_db"
)
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
CAMPUS_TIMEZONE = os.getenv("CAMPUS_TIMEZONE", "Asia/Kolkata")
API_V1_PREFIX = os.getenv("API_V1_PREFIX", "/api/v1")


def _build_engine_kwargs(url: str) -> dict:
    """Tune engine options for PostgreSQL while staying SQLite-safe for tests."""
    if url.startswith("sqlite"):
        return {
            "connect_args": {"check_same_thread": False},
            "future": True,
        }
    return {
        "pool_pre_ping": True,
        "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
        "future": True,
    }


engine = create_engine(DATABASE_URL, **_build_engine_kwargs(DATABASE_URL))

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)


class Base(DeclarativeBase):
    """Shared SQLAlchemy declarative base for CampusEats AI modules."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
