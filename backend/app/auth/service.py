"""Authentication service orchestrating Supabase Auth, JWT validation, and profile sync."""

from __future__ import annotations

from typing import Any

from app.auth.schemas import (
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    SessionValidationResponse,
    TokenResponse,
)
from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    AuthenticationError,
    ConflictError,
    ForbiddenError,
)
from app.core.roles import UserRole, parse_role
from app.core.security import JWTVerifier, validate_college_email_or_raise
from app.database.supabase import SupabaseAuthProvider
from app.users.repository import UserProfileRepositoryProtocol
from app.users.schemas import AuthenticatedUser


def _is_duplicate_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(term in msg for term in ("already registered", "already exists", "duplicate", "user_already_exists"))


def _is_invalid_credentials_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(term in msg for term in ("invalid login", "invalid credentials", "wrong password", "email not confirmed"))


def _is_email_not_confirmed_error(exc: Exception) -> bool:
    return "email not confirmed" in str(exc).lower()


class AuthService:
    """Core authentication workflows independent of other CampusEats modules."""

    def __init__(
        self,
        *,
        settings: Settings,
        supabase_auth: SupabaseAuthProvider,
        jwt_verifier: JWTVerifier,
        user_repo: UserProfileRepositoryProtocol,
    ) -> None:
        self._settings = settings
        self._supabase = supabase_auth
        self._jwt_verifier = jwt_verifier
        self._user_repo = user_repo

    def _safe_sync_profile(
        self,
        *,
        user_id: str,
        email: str | None,
        full_name: str | None,
        role: UserRole,
        student_id: str | None = None,
        phone: str | None = None,
        department: str | None = None,
        email_verified: bool = False,
    ) -> None:
        """Persist profile metadata into PostgreSQL if enabled and configured."""
        if not (self._settings.db_use_postgres and self._settings.database_url):
            return
        try:
            self._user_repo.upsert_profile(
                user_id=user_id,
                email=email,
                full_name=full_name,
                role=role,
                student_id=student_id,
                phone=phone,
                department=department,
                email_verified=email_verified,
            )
        except Exception:
            # Keep registration/login resilient while the shared DB contract is provisional.
            pass

    def _build_authenticated_user(
        self,
        user_data: dict[str, Any],
        *,
        session_id: str | None = None,
    ) -> AuthenticatedUser:
        user_id = str(user_data.get("id") or user_data.get("sub") or "")
        email = user_data.get("email")
        app_meta = user_data.get("app_metadata") or {}
        user_meta = user_data.get("user_metadata") or {}
        if not isinstance(app_meta, dict):
            app_meta = {}
        if not isinstance(user_meta, dict):
            user_meta = {}

        profile = None
        if user_id and self._settings.db_use_postgres and self._settings.database_url:
            try:
                profile = self._user_repo.get_by_id(user_id)
            except Exception:
                profile = None

        default_role = parse_role(self._settings.default_registration_role, default=UserRole.STUDENT)
        role = profile.role if profile is not None else parse_role(app_meta.get("role"), default=default_role)
        email_verified = bool(
            user_data.get("email_confirmed_at")
            or user_data.get("confirmed_at")
            or app_meta.get("email_verified")
            or user_meta.get("email_verified")
            or (profile.email_verified if profile is not None else False)
        )
        is_active = profile.is_active if profile is not None else True
        full_name = (
            profile.full_name
            if profile is not None and profile.full_name
            else user_meta.get("full_name")
        )

        return AuthenticatedUser(
            id=user_id,
            email=email or (profile.email if profile is not None else None),
            role=role,
            full_name=full_name,
            email_verified=email_verified,
            is_active=is_active,
            session_id=session_id,
        )

    def register_student(self, payload: RegisterRequest) -> RegisterResponse:
        """Register a new student account restricted to configured college email domains."""
        normalized_email = validate_college_email_or_raise(str(payload.email), self._settings)
        default_role = parse_role(self._settings.default_registration_role, default=UserRole.STUDENT)

        metadata: dict[str, Any] = {
            "full_name": payload.full_name,
            "student_id": payload.student_id,
            "phone": payload.phone,
            "department": payload.department,
        }

        try:
            result = self._supabase.sign_up(
                email=normalized_email,
                password=payload.password,
                metadata={k: v for k, v in metadata.items() if v is not None},
                email_redirect_to=self._settings.email_redirect_url,
            )
        except AppError:
            raise
        except Exception as exc:
            if _is_duplicate_error(exc):
                raise ConflictError(
                    "An account with this email address already exists.",
                    error_code="email_already_registered",
                ) from exc
            raise AppError(
                f"Registration failed: {exc}",
                status_code=400,
                error_code="registration_failed",
            ) from exc

        user_data = result.user or {}
        session_data = result.session or {}
        user_id = str(user_data.get("id") or "")
        if not user_id:
            raise AppError(
                "Registration succeeded in upstream provider but returned no user ID.",
                status_code=502,
                error_code="invalid_auth_response",
            )

        email_verified = bool(user_data.get("email_confirmed_at") or user_data.get("confirmed_at"))

        self._safe_sync_profile(
            user_id=user_id,
            email=normalized_email,
            full_name=payload.full_name,
            role=default_role,
            student_id=payload.student_id,
            phone=payload.phone,
            department=payload.department,
            email_verified=email_verified,
        )

        verification_required = self._settings.require_email_verification and not email_verified
        message = (
            "Registration successful. Please verify your college email address before logging in."
            if verification_required
            else "Registration successful."
        )

        return RegisterResponse(
            message=message,
            user_id=user_id,
            email=normalized_email,
            role=default_role,
            email_verification_required=verification_required,
            email_verified=email_verified,
            access_token=session_data.get("access_token"),
            refresh_token=session_data.get("refresh_token"),
        )

    def resend_verification(self, email: str) -> MessageResponse:
        """Resend college email verification link via Supabase Auth."""
        normalized_email = validate_college_email_or_raise(email, self._settings)
        try:
            self._supabase.resend_verification_email(
                email=normalized_email,
                email_redirect_to=self._settings.email_redirect_url,
            )
        except AppError:
            raise
        except Exception:
            # Avoid account enumeration on resend.
            pass
        return MessageResponse(
            message="If an unverified account exists for this email, a verification link has been sent."
        )

    def login(self, payload: LoginRequest) -> TokenResponse:
        """Authenticate with email and password via Supabase Auth."""
        normalized_email = str(payload.email).strip().lower()
        try:
            result = self._supabase.sign_in_with_password(
                email=normalized_email,
                password=payload.password,
            )
        except AppError:
            raise
        except Exception as exc:
            if _is_email_not_confirmed_error(exc):
                raise ForbiddenError(
                    "Please verify your college email address before logging in.",
                    error_code="email_not_verified",
                ) from exc
            if _is_invalid_credentials_error(exc):
                raise AuthenticationError(
                    "Invalid email or password.",
                    error_code="invalid_credentials",
                ) from exc
            raise AuthenticationError(
                "Unable to complete login.",
                error_code="login_failed",
            ) from exc

        session_data = result.session or {}
        user_data = result.user or {}
        access_token = session_data.get("access_token")
        if not access_token:
            raise AuthenticationError("Authentication provider did not return an access token.")

        auth_user = self._build_authenticated_user(user_data)
        if not auth_user.is_active:
            raise ForbiddenError("This user account has been deactivated.", error_code="account_inactive")
        if self._settings.require_email_verification and not auth_user.email_verified:
            raise ForbiddenError(
                "Please verify your college email address before logging in.",
                error_code="email_not_verified",
            )

        return TokenResponse(
            access_token=access_token,
            refresh_token=session_data.get("refresh_token"),
            token_type=str(session_data.get("token_type") or "bearer").lower(),
            expires_in=session_data.get("expires_in"),
            user=auth_user,
        )

    def refresh_session(self, refresh_token: str) -> TokenResponse:
        """Exchange a refresh token for a new session token bundle."""
        try:
            result = self._supabase.refresh_session(refresh_token=refresh_token)
        except AppError:
            raise
        except Exception as exc:
            raise AuthenticationError(
                "Invalid or expired refresh token.",
                error_code="invalid_refresh_token",
            ) from exc

        session_data = result.session or {}
        user_data = result.user or {}
        access_token = session_data.get("access_token")
        if not access_token:
            raise AuthenticationError("Unable to refresh session.")

        auth_user = self._build_authenticated_user(user_data)
        return TokenResponse(
            access_token=access_token,
            refresh_token=session_data.get("refresh_token"),
            token_type=str(session_data.get("token_type") or "bearer").lower(),
            expires_in=session_data.get("expires_in"),
            user=auth_user,
        )

    def logout(self, access_token: str) -> MessageResponse:
        """Validate token and sign out the current session in Supabase Auth."""
        self._jwt_verifier.verify(access_token)
        try:
            self._supabase.sign_out(access_token=access_token)
        except AppError:
            raise
        except Exception:
            # Treat upstream sign-out hiccups as idempotent logout on the client side.
            pass
        return MessageResponse(message="Successfully logged out.")

    def request_password_recovery(self, email: str) -> MessageResponse:
        """Initiate password reset email without leaking account existence."""
        normalized_email = str(email).strip().lower()
        try:
            self._supabase.reset_password_for_email(
                email=normalized_email,
                redirect_to=self._settings.password_reset_redirect_url,
            )
        except AppError:
            raise
        except Exception:
            # Intentionally swallow upstream lookup errors to prevent user enumeration.
            pass
        return MessageResponse(
            message="If an account exists for this email, a password reset link has been sent."
        )

    def reset_password(self, access_token: str, payload: ResetPasswordRequest) -> MessageResponse:
        """Complete a password reset using a valid recovery/authenticated Bearer token."""
        self._jwt_verifier.verify(access_token)
        try:
            self._supabase.update_user_password(
                access_token=access_token,
                new_password=payload.new_password,
            )
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                f"Failed to update password: {exc}",
                status_code=400,
                error_code="password_reset_failed",
            ) from exc
        return MessageResponse(message="Password has been reset successfully.")

    def validate_session(self, access_token: str) -> SessionValidationResponse:
        """Cryptographically verify a JWT access token and return resolved user/session details."""
        token_payload = self._jwt_verifier.verify(access_token)
        auth_user = self._build_authenticated_user(
            {
                "id": token_payload.sub,
                "email": token_payload.email,
                "app_metadata": {**token_payload.app_metadata, **({"role": token_payload.role} if token_payload.role else {})},
                "user_metadata": token_payload.user_metadata,
                "email_confirmed_at": "verified" if token_payload.email_verified else None,
            },
            session_id=token_payload.session_id,
        )
        return SessionValidationResponse(
            valid=True,
            user=auth_user,
            expires_at=token_payload.exp,
            issued_at=token_payload.iat,
            session_id=token_payload.session_id,
        )
