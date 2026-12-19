"""Pydantic request and response schemas for authentication endpoints."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from app.core.roles import UserRole
from app.users.schemas import AuthenticatedUser


class RegisterRequest(BaseModel):
    """Student registration payload."""

    email: EmailStr = Field(..., description="College email address matching allowed domains.")
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=120)
    student_id: str | None = Field(default=None, max_length=50)
    phone: str | None = Field(default=None, max_length=25)
    department: str | None = Field(default=None, max_length=100)


class RegisterResponse(BaseModel):
    """Response returned after successful registration."""

    message: str
    user_id: str
    email: EmailStr
    role: UserRole = UserRole.STUDENT
    email_verification_required: bool = True
    email_verified: bool = False
    access_token: str | None = None
    refresh_token: str | None = None


class ResendVerificationRequest(BaseModel):
    """Payload to resend a college email verification link."""

    email: EmailStr


class LoginRequest(BaseModel):
    """Email/password login payload."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """Authenticated session token bundle returned on login or refresh."""

    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    user: AuthenticatedUser


class RefreshTokenRequest(BaseModel):
    """Refresh token exchange payload."""

    refresh_token: str = Field(..., min_length=1)


class ForgotPasswordRequest(BaseModel):
    """Password recovery initiation payload."""

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    """Password reset payload (requires a valid recovery/access Bearer token)."""

    new_password: str = Field(..., min_length=8, max_length=128)


class MessageResponse(BaseModel):
    """Generic status/confirmation message response."""

    message: str


class SessionValidationResponse(BaseModel):
    """Result of validating a Bearer JWT session."""

    valid: bool = True
    user: AuthenticatedUser
    expires_at: int | None = None
    issued_at: int | None = None
    session_id: str | None = None
