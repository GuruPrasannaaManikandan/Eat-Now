"""User profile and RBAC management service."""

from __future__ import annotations

from app.core.exceptions import NotFoundError
from app.core.roles import UserRole
from app.users.repository import UserProfileRepositoryProtocol
from app.users.schemas import (
    AuthenticatedUser,
    UserProfileListResponse,
    UserProfileResponse,
    UserProfileUpdateRequest,
)


class UserService:
    """Business logic for retrieving/updating user profiles and assigning roles."""

    def __init__(self, repository: UserProfileRepositoryProtocol) -> None:
        self._repo = repository

    def get_my_profile(self, current_user: AuthenticatedUser) -> UserProfileResponse:
        profile = self._repo.get_by_id(current_user.id)
        if profile is None:
            # Graceful fallback when profile row has not yet been synced in PostgreSQL.
            return UserProfileResponse(
                id=current_user.id,
                email=current_user.email,
                full_name=current_user.full_name,
                role=current_user.role,
                is_active=current_user.is_active,
                email_verified=current_user.email_verified,
            )
        return profile

    def update_my_profile(
        self, current_user: AuthenticatedUser, payload: UserProfileUpdateRequest
    ) -> UserProfileResponse:
        updates = payload.model_dump(exclude_unset=True)
        existing = self._repo.get_by_id(current_user.id)
        if existing is None:
            return self._repo.upsert_profile(
                user_id=current_user.id,
                email=current_user.email,
                full_name=updates.get("full_name", current_user.full_name),
                role=current_user.role,
                student_id=updates.get("student_id"),
                phone=updates.get("phone"),
                department=updates.get("department"),
                email_verified=current_user.email_verified,
                is_active=current_user.is_active,
            )
        updated = self._repo.update_profile(current_user.id, updates)
        if updated is None:
            raise NotFoundError("User profile not found.", error_code="profile_not_found")
        return updated

    def get_profile_by_id(self, user_id: str) -> UserProfileResponse:
        profile = self._repo.get_by_id(user_id)
        if profile is None:
            raise NotFoundError("User profile not found.", error_code="profile_not_found")
        return profile

    def list_profiles(self, *, limit: int = 50, offset: int = 0) -> UserProfileListResponse:
        items = self._repo.list_profiles(limit=limit, offset=offset)
        return UserProfileListResponse(
            items=items,
            count=len(items),
            metadata={"limit": limit, "offset": offset},
        )

    def assign_role(self, user_id: str, role: UserRole) -> UserProfileResponse:
        updated = self._repo.update_role(user_id, role)
        if updated is None:
            raise NotFoundError("User profile not found.", error_code="profile_not_found")
        return updated
