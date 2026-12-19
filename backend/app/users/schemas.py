"""Pydantic schemas for authenticated identity and user profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.roles import UserRole


class AuthenticatedUser(BaseModel):
    """Canonical identity object injected into route handlers across CampusEats modules."""

    model_config = ConfigDict(from_attributes=True)

    id: str = Field(..., description="Supabase Auth user UUID (`sub` claim).")
    email: EmailStr | None = Field(default=None, description="Verified user email address.")
    role: UserRole = Field(default=UserRole.STUDENT, description="Resolved CampusEats RBAC role.")
    full_name: str | None = Field(default=None, description="Display name if available.")
    email_verified: bool = Field(default=False, description="Whether the email has been verified.")
    is_active: bool = Field(default=True, description="Whether the account is active.")
    session_id: str | None = Field(default=None, description="JWT session identifier, if present.")


class UserProfileResponse(BaseModel):
    """Public/authenticated representation of a user profile."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr | None = None
    full_name: str | None = None
    role: UserRole = UserRole.STUDENT
    student_id: str | None = None
    phone: str | None = None
    department: str | None = None
    is_active: bool = True
    email_verified: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UserProfileUpdateRequest(BaseModel):
    """Fields a user is permitted to update on their own profile.

    NOTE: `role`, `is_active`, and `email_verified` are intentionally excluded
    to prevent privilege escalation.
    """

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    student_id: str | None = Field(default=None, max_length=50)
    phone: str | None = Field(default=None, max_length=25)
    department: str | None = Field(default=None, max_length=100)


class UserRoleUpdateRequest(BaseModel):
    """Admin-only payload for updating a user's RBAC role."""

    role: UserRole


class UserProfileListResponse(BaseModel):
    """Paginated/bounded list of user profiles for administrative views."""

    items: list[UserProfileResponse]
    count: int
    metadata: dict[str, Any] = Field(default_factory=dict)
