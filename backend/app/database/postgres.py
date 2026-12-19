"""PostgreSQL connection helper for provisional profile and role lookups.

IMPORTANT: This module intentionally contains NO DDL/migrations and does NOT
create, alter, or drop any shared database tables. All schema, table, and
column identifiers are loaded from `Settings` so they can be aligned once the
integration lead finalizes the shared database contract.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError


class PostgresDatabase:
    """Thin psycopg (v3) connection wrapper with safe dictionary rows."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def is_configured(self) -> bool:
        return bool(self._settings.db_use_postgres and self._settings.database_url)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        """Yield a PostgreSQL connection configured with dict_row factory."""
        if not self.is_configured:
            raise ServiceUnavailableError(
                "PostgreSQL is not configured. Set DATABASE_URL and DB_USE_POSTGRES=true.",
                error_code="postgres_not_configured",
            )
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise ServiceUnavailableError(
                "The `psycopg` Python package is not installed.",
                error_code="psycopg_missing",
            ) from exc

        conn = psycopg.connect(
            self._settings.database_url,
            connect_timeout=self._settings.db_connect_timeout_seconds,
            row_factory=dict_row,
        )
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ping(self) -> bool:
        """Execute a lightweight connectivity check (`SELECT 1`)."""
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                row = cur.fetchone()
                return bool(row and row.get("ok") == 1)
