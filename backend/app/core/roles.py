"""Role definitions and RBAC hierarchy helpers for CampusEats AI."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    """Canonical CampusEats AI roles."""

    STUDENT = "student"
    CANTEEN_STAFF = "canteen_staff"
    CANTEEN_OWNER = "canteen_owner"
    SUPER_ADMIN = "super_admin"


# Higher numeric rank indicates broader administrative authority.
ROLE_HIERARCHY: dict[UserRole, int] = {
    UserRole.STUDENT: 10,
    UserRole.CANTEEN_STAFF: 20,
    UserRole.CANTEEN_OWNER: 30,
    UserRole.SUPER_ADMIN: 100,
}


def parse_role(value: str | UserRole | None, default: UserRole = UserRole.STUDENT) -> UserRole:
    """Safely convert a raw role string into a `UserRole` enum."""
    if isinstance(value, UserRole):
        return value
    if not value:
        return default
    try:
        return UserRole(value.strip().lower())
    except ValueError:
        return default


def has_required_role(user_role: UserRole, allowed_roles: set[UserRole]) -> bool:
    """Return True if `user_role` is explicitly in `allowed_roles`."""
    return user_role in allowed_roles


def has_minimum_role(user_role: UserRole, minimum_role: UserRole) -> bool:
    """Return True if `user_role` meets or exceeds `minimum_role` in the hierarchy."""
    return ROLE_HIERARCHY.get(user_role, 0) >= ROLE_HIERARCHY.get(minimum_role, 0)
