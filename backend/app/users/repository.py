"""Provisional PostgreSQL repository for user profiles and roles.

All schema, table, and column names are read from `Settings` and safely
quoted with `psycopg.sql.Identifier` to prevent SQL injection while keeping
the module decoupled from the not-yet-finalized shared database schema.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from app.core.config import Settings
from app.core.roles import UserRole, parse_role
from app.database.postgres import PostgresDatabase
from app.users.schemas import UserProfileResponse


class UserProfileRepositoryProtocol(Protocol):
    """Contract implemented by the PostgreSQL repository and unit-test fakes."""

    def get_by_id(self, user_id: str) -> UserProfileResponse | None: ...

    def upsert_profile(
        self,
        *,
        user_id: str,
        email: str | None,
        full_name: str | None = None,
        role: UserRole = UserRole.STUDENT,
        student_id: str | None = None,
        phone: str | None = None,
        department: str | None = None,
        email_verified: bool = False,
        is_active: bool = True,
    ) -> UserProfileResponse: ...

    def update_profile(self, user_id: str, fields: dict[str, Any]) -> UserProfileResponse | None: ...

    def update_role(self, user_id: str, role: UserRole) -> UserProfileResponse | None: ...

    def list_profiles(self, *, limit: int = 50, offset: int = 0) -> list[UserProfileResponse]: ...


class PostgresUserProfileRepository:
    """PostgreSQL implementation using configurable provisional table/column mappings."""

    def __init__(self, settings: Settings, db: PostgresDatabase) -> None:
        self._settings = settings
        self._db = db

    def _map_row(self, row: dict[str, Any] | None) -> UserProfileResponse | None:
        if not row:
            return None
        s = self._settings
        return UserProfileResponse(
            id=str(row[s.db_user_id_column]),
            email=row.get(s.db_email_column),
            full_name=row.get(s.db_full_name_column),
            role=parse_role(row.get(s.db_role_column), default=UserRole.STUDENT),
            student_id=row.get(s.db_student_id_column),
            phone=row.get(s.db_phone_column),
            department=row.get(s.db_department_column),
            is_active=bool(row.get(s.db_is_active_column, True)),
            email_verified=bool(row.get(s.db_email_verified_column, False)),
            created_at=row.get(s.db_created_at_column),
            updated_at=row.get(s.db_updated_at_column),
        )

    def _fetch_role_from_roles_table(self, conn: Any, user_id: str) -> UserRole | None:
        s = self._settings
        if not s.db_roles_table:
            return None
        from psycopg import sql

        query = sql.SQL("SELECT {role_col} FROM {schema}.{roles_table} WHERE {uid_col} = %s LIMIT 1").format(
            role_col=sql.Identifier(s.db_roles_name_column),
            schema=sql.Identifier(s.db_schema),
            roles_table=sql.Identifier(s.db_roles_table),
            uid_col=sql.Identifier(s.db_roles_user_id_column),
        )
        with conn.cursor() as cur:
            cur.execute(query, (user_id,))
            row = cur.fetchone()
            if not row:
                return None
            return parse_role(row.get(s.db_roles_name_column))

    def get_by_id(self, user_id: str) -> UserProfileResponse | None:
        from psycopg import sql

        s = self._settings
        query = sql.SQL("SELECT * FROM {schema}.{table} WHERE {uid_col} = %s LIMIT 1").format(
            schema=sql.Identifier(s.db_schema),
            table=sql.Identifier(s.db_profiles_table),
            uid_col=sql.Identifier(s.db_user_id_column),
        )
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (user_id,))
                profile = self._map_row(cur.fetchone())
            if profile and s.db_roles_table:
                mapped_role = self._fetch_role_from_roles_table(conn, user_id)
                if mapped_role is not None:
                    profile = profile.model_copy(update={"role": mapped_role})
            return profile

    def upsert_profile(
        self,
        *,
        user_id: str,
        email: str | None,
        full_name: str | None = None,
        role: UserRole = UserRole.STUDENT,
        student_id: str | None = None,
        phone: str | None = None,
        department: str | None = None,
        email_verified: bool = False,
        is_active: bool = True,
    ) -> UserProfileResponse:
        from psycopg import sql

        s = self._settings
        now = datetime.now(timezone.utc)
        columns = [
            s.db_user_id_column,
            s.db_email_column,
            s.db_full_name_column,
            s.db_role_column,
            s.db_student_id_column,
            s.db_phone_column,
            s.db_department_column,
            s.db_email_verified_column,
            s.db_is_active_column,
            s.db_created_at_column,
            s.db_updated_at_column,
        ]
        values = (
            user_id,
            email,
            full_name,
            role.value,
            student_id,
            phone,
            department,
            email_verified,
            is_active,
            now,
            now,
        )
        query = sql.SQL(
            """
            INSERT INTO {schema}.{table} ({cols})
            VALUES ({placeholders})
            ON CONFLICT ({uid_col}) DO UPDATE SET
                {email_col} = EXCLUDED.{email_col},
                {full_name_col} = COALESCE(EXCLUDED.{full_name_col}, {schema}.{table}.{full_name_col}),
                {student_id_col} = COALESCE(EXCLUDED.{student_id_col}, {schema}.{table}.{student_id_col}),
                {phone_col} = COALESCE(EXCLUDED.{phone_col}, {schema}.{table}.{phone_col}),
                {department_col} = COALESCE(EXCLUDED.{department_col}, {schema}.{table}.{department_col}),
                {email_verified_col} = EXCLUDED.{email_verified_col},
                {updated_at_col} = EXCLUDED.{updated_at_col}
            RETURNING *
            """
        ).format(
            schema=sql.Identifier(s.db_schema),
            table=sql.Identifier(s.db_profiles_table),
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
            placeholders=sql.SQL(", ").join(sql.Placeholder() for _ in columns),
            uid_col=sql.Identifier(s.db_user_id_column),
            email_col=sql.Identifier(s.db_email_column),
            full_name_col=sql.Identifier(s.db_full_name_column),
            student_id_col=sql.Identifier(s.db_student_id_column),
            phone_col=sql.Identifier(s.db_phone_column),
            department_col=sql.Identifier(s.db_department_column),
            email_verified_col=sql.Identifier(s.db_email_verified_column),
            updated_at_col=sql.Identifier(s.db_updated_at_column),
        )
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, values)
                profile = self._map_row(cur.fetchone())
            assert profile is not None
            return profile

    def update_profile(self, user_id: str, fields: dict[str, Any]) -> UserProfileResponse | None:
        from psycopg import sql

        s = self._settings
        column_map = {
            "full_name": s.db_full_name_column,
            "student_id": s.db_student_id_column,
            "phone": s.db_phone_column,
            "department": s.db_department_column,
        }
        assignments = []
        params: list[Any] = []
        for field_name, value in fields.items():
            if field_name in column_map:
                assignments.append(sql.SQL("{} = %s").format(sql.Identifier(column_map[field_name])))
                params.append(value)

        if not assignments:
            return self.get_by_id(user_id)

        assignments.append(sql.SQL("{} = %s").format(sql.Identifier(s.db_updated_at_column)))
        params.append(datetime.now(timezone.utc))
        params.append(user_id)

        query = sql.SQL("UPDATE {schema}.{table} SET {sets} WHERE {uid_col} = %s RETURNING *").format(
            schema=sql.Identifier(s.db_schema),
            table=sql.Identifier(s.db_profiles_table),
            sets=sql.SQL(", ").join(assignments),
            uid_col=sql.Identifier(s.db_user_id_column),
        )
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                return self._map_row(cur.fetchone())

    def update_role(self, user_id: str, role: UserRole) -> UserProfileResponse | None:
        from psycopg import sql

        s = self._settings
        now = datetime.now(timezone.utc)
        with self._db.connection() as conn:
            if s.db_roles_table:
                role_query = sql.SQL(
                    """
                    INSERT INTO {schema}.{roles_table} ({uid_col}, {role_col})
                    VALUES (%s, %s)
                    ON CONFLICT ({uid_col}) DO UPDATE SET {role_col} = EXCLUDED.{role_col}
                    """
                ).format(
                    schema=sql.Identifier(s.db_schema),
                    roles_table=sql.Identifier(s.db_roles_table),
                    uid_col=sql.Identifier(s.db_roles_user_id_column),
                    role_col=sql.Identifier(s.db_roles_name_column),
                )
                with conn.cursor() as cur:
                    cur.execute(role_query, (user_id, role.value))
            profile_query = sql.SQL(
                "UPDATE {schema}.{table} SET {role_col} = %s, {updated_col} = %s WHERE {uid_col} = %s RETURNING *"
            ).format(
                schema=sql.Identifier(s.db_schema),
                table=sql.Identifier(s.db_profiles_table),
                role_col=sql.Identifier(s.db_role_column),
                updated_col=sql.Identifier(s.db_updated_at_column),
                uid_col=sql.Identifier(s.db_user_id_column),
            )
            with conn.cursor() as cur:
                cur.execute(profile_query, (role.value, now, user_id))
                return self._map_row(cur.fetchone())

    def list_profiles(self, *, limit: int = 50, offset: int = 0) -> list[UserProfileResponse]:
        from psycopg import sql

        s = self._settings
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        query = sql.SQL(
            "SELECT * FROM {schema}.{table} ORDER BY {created_col} DESC LIMIT %s OFFSET %s"
        ).format(
            schema=sql.Identifier(s.db_schema),
            table=sql.Identifier(s.db_profiles_table),
            created_col=sql.Identifier(s.db_created_at_column),
        )
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (safe_limit, safe_offset))
                rows = cur.fetchall() or []
                return [p for row in rows if (p := self._map_row(row)) is not None]
