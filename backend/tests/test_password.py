"""Tests for password recovery and password reset endpoints."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from tests.conftest import FakeSupabaseAuth, make_jwt


def test_forgot_password_sends_recovery_email(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "alice@university.edu"},
    )
    assert response.status_code == 200
    assert "alice@university.edu" in fake_supabase.recovery_emails_sent


def test_forgot_password_does_not_leak_errors(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    fake_supabase.raise_on_recovery = Exception("User not found")
    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nonexistent@university.edu"},
    )
    assert response.status_code == 200
    assert "password reset link" in response.json()["message"].lower()


def test_reset_password_success_with_valid_token(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    token = make_jwt(sub="student-1", email="alice@university.edu")
    response = client.post(
        "/api/v1/auth/reset-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"new_password": "NewSecurePassword456!"},
    )
    assert response.status_code == 200
    assert fake_supabase.updated_passwords == [(token, "NewSecurePassword456!")]


def test_reset_password_requires_bearer_token(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/reset-password",
        json={"new_password": "NewSecurePassword456!"},
    )
    assert response.status_code == 401


def test_reset_password_rejects_expired_token(client: TestClient) -> None:
    expired = make_jwt(expires_delta=timedelta(minutes=-5))
    response = client.post(
        "/api/v1/auth/reset-password",
        headers={"Authorization": f"Bearer {expired}"},
        json={"new_password": "NewSecurePassword456!"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"
