"""Tests for student registration and college email domain verification."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.roles import UserRole
from tests.conftest import FakeSupabaseAuth, FakeUserProfileRepository


def test_register_student_allowed_domain(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "alice@university.edu",
            "password": "StrongPassword123!",
            "full_name": "Alice Kumar",
            "student_id": "CS2026001",
            "department": "CSE",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "alice@university.edu"
    assert data["role"] == "student"
    assert data["email_verification_required"] is True
    assert data["email_verified"] is False

    stored = fake_repo.get_by_id(data["user_id"])
    assert stored is not None
    assert stored.role == UserRole.STUDENT
    assert stored.student_id == "CS2026001"


def test_register_student_allowed_subdomain(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "bob@cs.university.edu",
            "password": "StrongPassword123!",
            "full_name": "Bob Nair",
        },
    )
    assert response.status_code == 201
    assert response.json()["email"] == "bob@cs.university.edu"


def test_register_rejects_disallowed_email_domain(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "outsider@gmail.com",
            "password": "StrongPassword123!",
            "full_name": "Outsider User",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_email_domain"


def test_register_duplicate_email_returns_conflict(client: TestClient) -> None:
    payload = {
        "email": "charlie@college.ac.in",
        "password": "StrongPassword123!",
        "full_name": "Charlie Dev",
    }
    first = client.post("/api/v1/auth/register", json=payload)
    assert first.status_code == 201

    second = client.post("/api/v1/auth/register", json=payload)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "email_already_registered"


def test_resend_verification_email(
    client: TestClient,
    fake_supabase: FakeSupabaseAuth,
) -> None:
    response = client.post(
        "/api/v1/auth/verify-email/resend",
        json={"email": "alice@university.edu"},
    )
    assert response.status_code == 200
    assert "alice@university.edu" in fake_supabase.verification_emails_sent


def test_resend_verification_rejects_non_college_domain(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/verify-email/resend",
        json={"email": "alice@yahoo.com"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_email_domain"
