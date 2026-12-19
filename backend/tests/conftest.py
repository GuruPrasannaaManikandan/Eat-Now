"""Shared fixtures, mocked Supabase Auth provider, in-memory repository, and JWT factory."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_jwt_verifier,
    get_supabase_auth_provider,
    get_user_repository,
)
from app.core.roles import UserRole
from app.core.security import JWTVerifier
from app.database.supabase import SupabaseAuthResult
from app.main import create_app
from app.users.schemas import UserProfileResponse

TEST_JWT_SECRET = "test-super-secret-jwt-key-at-least-32-chars-long"
TEST_SUPABASE_URL = "https://mock-project.supabase.co"
TEST_ISSUER = f"{TEST_SUPABASE_URL}/auth/v1"
TEST_AUDIENCE = "authenticated"


def make_test_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "app_env": "testing",
        "allowed_email_domains": ["university.edu", "college.ac.in"],
        "enforce_allowed_email_domains": True,
        "require_email_verification": True,
        "supabase_url": TEST_SUPABASE_URL,
        "supabase_anon_key": "mock-anon-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_algorithms": ["HS256"],
        "supabase_jwt_audience": TEST_AUDIENCE,
        "supabase_jwt_issuer": TEST_ISSUER,
        "jwt_leeway_seconds": 5,
        "db_use_postgres": True,
        "database_url": "postgresql://mock:mock@localhost:5432/mockdb",
        "default_registration_role": "student",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def make_jwt(
    *,
    sub: str = "user-student-1",
    email: str = "alice@university.edu",
    role: str = "student",
    email_verified: bool = True,
    expires_delta: timedelta = timedelta(hours=1),
    secret: str = TEST_JWT_SECRET,
    audience: str = TEST_AUDIENCE,
    issuer: str = TEST_ISSUER,
    session_id: str | None = "sess-001",
    extra_user_metadata: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": sub,
        "email": email,
        "aud": audience,
        "iss": issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "app_metadata": {"role": role, "email_verified": email_verified},
        "user_metadata": {"full_name": "Alice Kumar", **(extra_user_metadata or {})},
        "email_verified": email_verified,
    }
    if session_id is not None:
        claims["session_id"] = session_id
    return jwt.encode(claims, secret, algorithm="HS256")


class FakeSupabaseAuth:
    """In-memory mock implementation of `SupabaseAuthProvider`."""

    def __init__(self) -> None:
        self.users_by_email: dict[str, dict[str, Any]] = {}
        self.passwords_by_email: dict[str, str] = {}
        self.signed_out_tokens: list[str] = []
        self.recovery_emails_sent: list[str] = []
        self.verification_emails_sent: list[str] = []
        self.updated_passwords: list[tuple[str, str]] = []
        self.raise_on_recovery: Exception | None = None
        self.raise_on_sign_up: Exception | None = None
        self.raise_on_login: Exception | None = None
        self._counter = 0

    def seed_user(
        self,
        *,
        user_id: str,
        email: str,
        password: str,
        role: str = "student",
        full_name: str = "Test User",
        email_verified: bool = True,
    ) -> dict[str, Any]:
        user = {
            "id": user_id,
            "email": email.lower(),
            "app_metadata": {"role": role},
            "user_metadata": {"full_name": full_name},
            "email_confirmed_at": "2026-01-01T00:00:00Z" if email_verified else None,
        }
        self.users_by_email[email.lower()] = user
        self.passwords_by_email[email.lower()] = password
        return user

    def sign_up(
        self,
        *,
        email: str,
        password: str,
        metadata: dict[str, Any] | None = None,
        email_redirect_to: str | None = None,
    ) -> SupabaseAuthResult:
        if self.raise_on_sign_up is not None:
            raise self.raise_on_sign_up
        key = email.lower()
        if key in self.users_by_email:
            raise Exception("User already registered")
        self._counter += 1
        user = {
            "id": f"new-user-{self._counter}",
            "email": key,
            "app_metadata": {"role": "student"},
            "user_metadata": metadata or {},
            "email_confirmed_at": None,
        }
        self.users_by_email[key] = user
        self.passwords_by_email[key] = password
        return SupabaseAuthResult(user=user, session=None)

    def sign_in_with_password(self, *, email: str, password: str) -> SupabaseAuthResult:
        if self.raise_on_login is not None:
            raise self.raise_on_login
        key = email.lower()
        user = self.users_by_email.get(key)
        if not user or self.passwords_by_email.get(key) != password:
            raise Exception("Invalid login credentials")
        if not user.get("email_confirmed_at"):
            raise Exception("Email not confirmed")
        token = make_jwt(
            sub=user["id"],
            email=user["email"],
            role=user["app_metadata"].get("role", "student"),
            email_verified=True,
        )
        return SupabaseAuthResult(
            user=user,
            session={
                "access_token": token,
                "refresh_token": f"refresh-{user['id']}",
                "token_type": "bearer",
                "expires_in": 3600,
            },
        )

    def sign_out(self, *, access_token: str | None = None) -> None:
        if access_token:
            self.signed_out_tokens.append(access_token)

    def refresh_session(self, *, refresh_token: str) -> SupabaseAuthResult:
        if not refresh_token.startswith("refresh-"):
            raise Exception("Invalid refresh token")
        user_id = refresh_token.removeprefix("refresh-")
        user = next((u for u in self.users_by_email.values() if u["id"] == user_id), None)
        if not user:
            raise Exception("Invalid refresh token")
        token = make_jwt(
            sub=user["id"],
            email=user["email"],
            role=user["app_metadata"].get("role", "student"),
            email_verified=bool(user.get("email_confirmed_at")),
        )
        return SupabaseAuthResult(
            user=user,
            session={
                "access_token": token,
                "refresh_token": f"refresh-{user['id']}-new",
                "token_type": "bearer",
                "expires_in": 3600,
            },
        )

    def get_user(self, *, access_token: str) -> dict[str, Any] | None:
        verifier = JWTVerifier(make_test_settings())
        payload = verifier.verify(access_token)
        return self.users_by_email.get((payload.email or "").lower())

    def reset_password_for_email(self, *, email: str, redirect_to: str | None = None) -> None:
        if self.raise_on_recovery is not None:
            raise self.raise_on_recovery
        self.recovery_emails_sent.append(email.lower())

    def update_user_password(self, *, access_token: str, new_password: str) -> dict[str, Any] | None:
        self.updated_passwords.append((access_token, new_password))
        return {"updated": True}

    def resend_verification_email(self, *, email: str, email_redirect_to: str | None = None) -> None:
        self.verification_emails_sent.append(email.lower())


class FakeUserProfileRepository:
    """In-memory fake implementation of `UserProfileRepositoryProtocol`."""

    def __init__(self) -> None:
        self.profiles: dict[str, UserProfileResponse] = {}

    def get_by_id(self, user_id: str) -> UserProfileResponse | None:
        return self.profiles.get(user_id)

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
        now = datetime.now(timezone.utc)
        profile = UserProfileResponse(
            id=user_id,
            email=email,
            full_name=full_name,
            role=role,
            student_id=student_id,
            phone=phone,
            department=department,
            email_verified=email_verified,
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        self.profiles[user_id] = profile
        return profile

    def update_profile(self, user_id: str, fields: dict[str, Any]) -> UserProfileResponse | None:
        existing = self.profiles.get(user_id)
        if existing is None:
            return None
        allowed = {k: v for k, v in fields.items() if k in {"full_name", "student_id", "phone", "department"}}
        allowed["updated_at"] = datetime.now(timezone.utc)
        updated = existing.model_copy(update=allowed)
        self.profiles[user_id] = updated
        return updated

    def update_role(self, user_id: str, role: UserRole) -> UserProfileResponse | None:
        existing = self.profiles.get(user_id)
        if existing is None:
            return None
        updated = existing.model_copy(update={"role": role, "updated_at": datetime.now(timezone.utc)})
        self.profiles[user_id] = updated
        return updated

    def list_profiles(self, *, limit: int = 50, offset: int = 0) -> list[UserProfileResponse]:
        all_profiles = list(self.profiles.values())
        return all_profiles[offset : offset + limit]


@pytest.fixture()
def test_settings() -> Settings:
    return make_test_settings()


@pytest.fixture()
def fake_supabase() -> FakeSupabaseAuth:
    return FakeSupabaseAuth()


@pytest.fixture()
def fake_repo() -> FakeUserProfileRepository:
    return FakeUserProfileRepository()


@pytest.fixture()
def client(
    test_settings: Settings,
    fake_supabase: FakeSupabaseAuth,
    fake_repo: FakeUserProfileRepository,
) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_jwt_verifier] = lambda: JWTVerifier(test_settings)
    app.dependency_overrides[get_supabase_auth_provider] = lambda: fake_supabase
    app.dependency_overrides[get_user_repository] = lambda: fake_repo
    return TestClient(app)
