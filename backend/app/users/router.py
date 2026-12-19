"""FastAPI routes for user profile retrieval, updates, and admin RBAC management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import (
    get_current_active_user,
    get_user_repository,
    require_roles,
)
from app.core.roles import UserRole
from app.users.repository import UserProfileRepositoryProtocol
from app.users.schemas import (
    AuthenticatedUser,
    UserProfileListResponse,
    UserProfileResponse,
    UserProfileUpdateRequest,
    UserRoleUpdateRequest,
)
from app.users.service import UserService

router = APIRouter(prefix="/users", tags=["Users & RBAC"])


def get_user_service(
    repo: Annotated[UserProfileRepositoryProtocol, Depends(get_user_repository)],
) -> UserService:
    return UserService(repo)


@router.get("/me", response_model=UserProfileResponse, summary="Get current user profile")
def get_my_profile(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_active_user)],
    service: Annotated[UserService, Depends(get_user_service)],
) -> UserProfileResponse:
    """Return the authenticated user's profile."""
    return service.get_my_profile(current_user)


@router.patch("/me", response_model=UserProfileResponse, summary="Update current user profile")
def update_my_profile(
    payload: UserProfileUpdateRequest,
    current_user: Annotated[AuthenticatedUser, Depends(get_current_active_user)],
    service: Annotated[UserService, Depends(get_user_service)],
) -> UserProfileResponse:
    """Update editable fields on the authenticated user's own profile."""
    return service.update_my_profile(current_user, payload)


@router.get(
    "",
    response_model=UserProfileListResponse,
    summary="List user profiles (Admin / Canteen Owner)",
)
def list_users(
    _actor: Annotated[
        AuthenticatedUser,
        Depends(require_roles(UserRole.CANTEEN_OWNER, UserRole.SUPER_ADMIN)),
    ],
    service: Annotated[UserService, Depends(get_user_service)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> UserProfileListResponse:
    """List registered user profiles. Restricted to `canteen_owner` and `super_admin`."""
    return service.list_profiles(limit=limit, offset=offset)


@router.get(
    "/{user_id}",
    response_model=UserProfileResponse,
    summary="Get user profile by ID (Staff / Owner / Admin)",
)
def get_user_by_id(
    user_id: str,
    _actor: Annotated[
        AuthenticatedUser,
        Depends(
            require_roles(
                UserRole.CANTEEN_STAFF,
                UserRole.CANTEEN_OWNER,
                UserRole.SUPER_ADMIN,
            )
        ),
    ],
    service: Annotated[UserService, Depends(get_user_service)],
) -> UserProfileResponse:
    """Fetch a user profile by ID. Restricted to staff, owners, and super admins."""
    return service.get_profile_by_id(user_id)


@router.patch(
    "/{user_id}/role",
    response_model=UserProfileResponse,
    summary="Update a user's RBAC role (Super Admin only)",
)
def update_user_role(
    user_id: str,
    payload: UserRoleUpdateRequest,
    _admin: Annotated[AuthenticatedUser, Depends(require_roles(UserRole.SUPER_ADMIN))],
    service: Annotated[UserService, Depends(get_user_service)],
) -> UserProfileResponse:
    """Assign a CampusEats role to a user. Restricted exclusively to `super_admin`."""
    return service.assign_role(user_id, payload.role)
