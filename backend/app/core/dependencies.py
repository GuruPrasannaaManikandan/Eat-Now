"""Reusable FastAPI dependencies for authentication, profile sync, and RBAC.

Other CampusEats AI modules (catalog, cart, orders, AI agent) can import
`get_current_user`, `get_current_active_user`, `require_roles`, and
`require_min_role` directly from this module.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, ForbiddenError
from app.core.roles import UserRole, has_minimum_role, has_required_role, parse_role
from app.core.security import JWTVerifier, TokenPayload
from app.database.postgres import PostgresDatabase
from app.database.supabase import SupabaseAuthProvider, SupabaseClientAdapter
from app.users.repository import PostgresUserProfileRepository, UserProfileRepositoryProtocol
from app.users.schemas import AuthenticatedUser

bearer_scheme = HTTPBearer(auto_error=False)


def get_jwt_verifier(settings: Annotated[Settings, Depends(get_settings)]) -> JWTVerifier:
    return JWTVerifier(settings)


def get_supabase_auth_provider(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SupabaseAuthProvider:
    return SupabaseClientAdapter(settings)


def get_postgres_db(settings: Annotated[Settings, Depends(get_settings)]) -> PostgresDatabase:
    return PostgresDatabase(settings)


def get_user_repository(
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[PostgresDatabase, Depends(get_postgres_db)],
) -> UserProfileRepositoryProtocol:
    return PostgresUserProfileRepository(settings, db)


def get_raw_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Bearer authentication token is required.", error_code="missing_token")
    return credentials.credentials


def get_token_payload(
    token: Annotated[str, Depends(get_raw_bearer_token)],
    verifier: Annotated[JWTVerifier, Depends(get_jwt_verifier)],
) -> TokenPayload:
    return verifier.verify(token)


def get_current_user(
    payload: Annotated[TokenPayload, Depends(get_token_payload)],
    settings: Annotated[Settings, Depends(get_settings)],
    repo: Annotated[UserProfileRepositoryProtocol, Depends(get_user_repository)],
) -> AuthenticatedUser:
    """Resolve the current authenticated user from the verified JWT and (optionally) PostgreSQL."""
    profile = None
    if settings.db_use_postgres and settings.database_url:
        try:
            profile = repo.get_by_id(payload.sub)
        except Exception:
            # Do not crash stateless JWT auth if provisional DB table is not yet provisioned;
            # fall back to verified JWT claims.
            profile = None

    default_role = parse_role(settings.default_registration_role, default=UserRole.STUDENT)
    role = profile.role if profile is not None else parse_role(payload.role, default=default_role)
    email_verified = bool(
        payload.email_verified or (profile.email_verified if profile is not None else False)
    )
    is_active = profile.is_active if profile is not None else True
    full_name = (
        profile.full_name
        if profile is not None and profile.full_name
        else payload.user_metadata.get("full_name")
    )

    return AuthenticatedUser(
        id=payload.sub,
        email=payload.email or (profile.email if profile is not None else None),
        role=role,
        full_name=full_name,
        email_verified=email_verified,
        is_active=is_active,
        session_id=payload.session_id,
    )


def get_current_active_user(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser:
    """Ensure the authenticated user is active (and email-verified when enforced)."""
    if not current_user.is_active:
        raise ForbiddenError("This user account has been deactivated.", error_code="account_inactive")
    if settings.require_email_verification and not current_user.email_verified:
        raise ForbiddenError(
            "Please verify your college email address before accessing this resource.",
            error_code="email_not_verified",
        )
    return current_user


def require_roles(*allowed_roles: UserRole) -> Callable[..., AuthenticatedUser]:
    """Dependency factory enforcing that the caller holds one of `allowed_roles`."""
    allowed_set = set(allowed_roles)

    def _checker(
        current_user: Annotated[AuthenticatedUser, Depends(get_current_active_user)],
    ) -> AuthenticatedUser:
        if not has_required_role(current_user.role, allowed_set):
            raise ForbiddenError(
                f"Insufficient role '{current_user.role.value}'. Required one of: "
                f"{', '.join(sorted(r.value for r in allowed_set))}.",
                error_code="insufficient_role",
            )
        return current_user

    return _checker


def require_min_role(minimum_role: UserRole) -> Callable[..., AuthenticatedUser]:
    """Dependency factory enforcing a minimum role in the CampusEats role hierarchy."""

    def _checker(
        current_user: Annotated[AuthenticatedUser, Depends(get_current_active_user)],
    ) -> AuthenticatedUser:
        if not has_minimum_role(current_user.role, minimum_role):
            raise ForbiddenError(
                f"Insufficient role '{current_user.role.value}'. Minimum required role: '{minimum_role.value}'.",
                error_code="insufficient_role",
            )
        return current_user

    return _checker
