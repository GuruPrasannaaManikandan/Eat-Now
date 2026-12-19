"""Tests for user profile retrieval/updates and RBAC across all four CampusEats roles."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.roles import UserRole
from tests.conftest import FakeUserProfileRepository, make_jwt


def _auth_header(role: UserRole, user_id: str | None = None) -> dict[str, str]:
    uid = user_id or f"user-{role.value}"
    token = make_jwt(sub=uid, email=f"{role.value}@university.edu", role=role.value)
    return {"Authorization": f"Bearer {token}"}


def test_get_my_profile(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
) -> None:
    fake_repo.upsert_profile(
        user_id="user-student",
        email="student@university.edu",
        full_name="Priya S",
        role=UserRole.STUDENT,
        student_id="IT2026042",
        department="IT",
        email_verified=True,
    )
    response = client.get("/api/v1/users/me", headers=_auth_header(UserRole.STUDENT))
    assert response.status_code == 200
    data = response.json()
    assert data["full_name"] == "Priya S"
    assert data["student_id"] == "IT2026042"
    assert data["role"] == "student"


def test_update_my_profile_blocks_role_escalation(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
) -> None:
    fake_repo.upsert_profile(
        user_id="user-student",
        email="student@university.edu",
        full_name="Priya S",
        role=UserRole.STUDENT,
        email_verified=True,
    )
    response = client.patch(
        "/api/v1/users/me",
        headers=_auth_header(UserRole.STUDENT),
        json={"full_name": "Priya Sharma", "phone": "9876543210", "role": "super_admin"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["full_name"] == "Priya Sharma"
    assert data["phone"] == "9876543210"
    assert data["role"] == "student"


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (UserRole.STUDENT, 403),
        (UserRole.CANTEEN_STAFF, 403),
        (UserRole.CANTEEN_OWNER, 200),
        (UserRole.SUPER_ADMIN, 200),
    ],
)
def test_list_users_rbac(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
    role: UserRole,
    expected_status: int,
) -> None:
    fake_repo.upsert_profile(
        user_id="sample-1",
        email="sample@university.edu",
        full_name="Sample Student",
        role=UserRole.STUDENT,
        email_verified=True,
    )
    response = client.get("/api/v1/users", headers=_auth_header(role))
    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (UserRole.STUDENT, 403),
        (UserRole.CANTEEN_STAFF, 200),
        (UserRole.CANTEEN_OWNER, 200),
        (UserRole.SUPER_ADMIN, 200),
    ],
)
def test_get_user_by_id_rbac(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
    role: UserRole,
    expected_status: int,
) -> None:
    fake_repo.upsert_profile(
        user_id="target-user",
        email="target@university.edu",
        full_name="Target Student",
        role=UserRole.STUDENT,
        email_verified=True,
    )
    response = client.get("/api/v1/users/target-user", headers=_auth_header(role))
    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("actor_role", "expected_status"),
    [
        (UserRole.STUDENT, 403),
        (UserRole.CANTEEN_STAFF, 403),
        (UserRole.CANTEEN_OWNER, 403),
        (UserRole.SUPER_ADMIN, 200),
    ],
)
def test_update_user_role_super_admin_only(
    client: TestClient,
    fake_repo: FakeUserProfileRepository,
    actor_role: UserRole,
    expected_status: int,
) -> None:
    fake_repo.upsert_profile(
        user_id="target-user",
        email="target@university.edu",
        full_name="Target Student",
        role=UserRole.STUDENT,
        email_verified=True,
    )
    response = client.patch(
        "/api/v1/users/target-user/role",
        headers=_auth_header(actor_role),
        json={"role": "canteen_staff"},
    )
    assert response.status_code == expected_status
    if expected_status == 200:
        assert response.json()["role"] == "canteen_staff"
