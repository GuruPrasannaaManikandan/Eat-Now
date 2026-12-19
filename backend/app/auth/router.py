"""FastAPI router for authentication endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.auth.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SessionValidationResponse,
    TokenResponse,
)
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_jwt_verifier,
    get_raw_bearer_token,
    get_supabase_auth_provider,
    get_user_repository,
)
from app.core.security import JWTVerifier
from app.database.supabase import SupabaseAuthProvider
from app.users.repository import UserProfileRepositoryProtocol

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_service(
    settings: Annotated[Settings, Depends(get_settings)],
    supabase_auth: Annotated[SupabaseAuthProvider, Depends(get_supabase_auth_provider)],
    jwt_verifier: Annotated[JWTVerifier, Depends(get_jwt_verifier)],
    user_repo: Annotated[UserProfileRepositoryProtocol, Depends(get_user_repository)],
) -> AuthService:
    return AuthService(
        settings=settings,
        supabase_auth=supabase_auth,
        jwt_verifier=jwt_verifier,
        user_repo=user_repo,
    )


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new student account",
)
def register(
    payload: RegisterRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> RegisterResponse:
    """Register a student using an email address from a configured college domain."""
    return service.register_student(payload)


@router.post(
    "/verify-email/resend",
    response_model=MessageResponse,
    summary="Resend college email verification link",
)
def resend_verification(
    payload: ResendVerificationRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    """Resend the email verification link for a college email address."""
    return service.resend_verification(str(payload.email))


@router.post("/login", response_model=TokenResponse, summary="Log in with email and password")
def login(
    payload: LoginRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Authenticate an existing user and return access/refresh tokens."""
    return service.login(payload)


@router.post("/refresh", response_model=TokenResponse, summary="Refresh authentication session")
def refresh_token(
    payload: RefreshTokenRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Exchange a valid refresh token for a new session token bundle."""
    return service.refresh_session(payload.refresh_token)


@router.post("/logout", response_model=MessageResponse, summary="Log out current session")
def logout(
    token: Annotated[str, Depends(get_raw_bearer_token)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    """Invalidate the caller's current Supabase session."""
    return service.logout(token)


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    summary="Request password recovery email",
)
def forgot_password(
    payload: ForgotPasswordRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    """Send a password recovery email if an account exists for the supplied address."""
    return service.request_password_recovery(str(payload.email))


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="Reset password with recovery/access token",
)
def reset_password(
    payload: ResetPasswordRequest,
    token: Annotated[str, Depends(get_raw_bearer_token)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    """Update the authenticated/recovering user's password."""
    return service.reset_password(token, payload)


@router.get(
    "/session",
    response_model=SessionValidationResponse,
    summary="Validate current JWT session",
)
def validate_session(
    token: Annotated[str, Depends(get_raw_bearer_token)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionValidationResponse:
    """Cryptographically verify the Bearer JWT and return resolved session claims."""
    return service.validate_session(token)
