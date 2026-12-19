"""Tests for login, logout, token refresh, and session validation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.roles import UserRole
from tests.conftest import FakeSupabaseAuth, FakeUserProfileRepository, make_jwt


def test_login_success(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
    fake_repo: FakeUserProfileRepository,
) -> None:
    fake_supabase.seed_user(
        user_id="student-1",
        email="alice@university.edu",
        password="CorrectPassword123!",
        role="student",
        full_name="Alice Kumar",
        email_verified=True,
    )
    fake_repo.upsert_profile(
        user_id="student-1",
        email="alice@university.edu",
        full_name="Alice Kumar",
        role=UserRole.STUDENT,
        email_verified=True,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@university.edu", "password": "CorrectPassword123!"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["refresh_token"] == "refresh-student-1"
    assert data["user"]["role"] == "student"


def test_login_invalid_credentials(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    fake_supabase.seed_user(
        user_id="student-1",
        email="alice@university.edu",
        password="CorrectPassword123!",
        email_verified=True,
    )
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@university.edu", "password": "WrongPassword!"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_login_unverified_email_blocked(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    fake_supabase.seed_user(
        user_id="student-unverified",
        email="unverified@university.edu",
        password="CorrectPassword123!",
        email_verified=False,
    )
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "unverified@university.edu", "password": "CorrectPassword123!"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_not_verified"


def test_login_inactive_user_blocked(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
    fake_repo: FakeUserProfileRepository,
) -> None:
    fake_supabase.seed_user(
        user_id="student-inactive",
        email="inactive@university.edu",
        password="CorrectPassword123!",
        email_verified=True,
    )
    fake_repo.upsert_profile(
        user_id="student-inactive",
        email="inactive@university.edu",
        role=UserRole.STUDENT,
        email_verified=True,
        is_active=False,
    )
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@university.edu", "password": "CorrectPassword123!"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_inactive"


def test_refresh_token_flow(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    fake_supabase.seed_user(
        user_id="student-1",
        email="alice@university.edu",
        password="CorrectPassword123!",
        email_verified=True,
    )
    response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": "refresh-student-1"},
    )
    assert response.status_code == 200
    assert response.json()["refresh_token"] == "refresh-student-1-new"


def test_logout_validates_and_signs_out(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    token = make_jwt(sub="student-1", email="alice@university.edu", role="student")
    response = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert token in fake_supabase.signed_out_tokens


def test_validate_session_endpoint(client: TestClient) -> None:
    token = make_jwt(
        sub="owner-1",
        email="owner@university.edu",
        role="canteen_owner",
        session_id="sess-xyz",
    )
    response = client.get(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["session_id"] == "sess-xyz"
    assert data["user"]["role"] == "canteen_owner"
