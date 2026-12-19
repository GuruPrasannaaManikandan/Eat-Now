"""Security utilities: college email domain verification and secure JWT validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jwt
from jwt import ExpiredSignatureError, InvalidAudienceError, InvalidIssuerError, InvalidTokenError, PyJWKClient

from app.core.config import Settings
from app.core.exceptions import AuthenticationError, ServiceUnavailableError, ValidationDomainError


@dataclass(frozen=True)
class TokenPayload:
    """Normalized, verified JWT payload extracted from a Supabase access token."""

    sub: str
    email: str | None
    role: str | None
    app_metadata: dict[str, Any]
    user_metadata: dict[str, Any]
    email_verified: bool
    session_id: str | None
    exp: int | None
    iat: int | None
    raw_claims: dict[str, Any]


def extract_email_domain(email: str) -> str:
    """Return lowercase domain portion of an email address."""
    normalized = email.strip().lower()
    if "@" not in normalized:
        raise ValidationDomainError("Invalid email address format.", error_code="invalid_email")
    return normalized.rsplit("@", 1)[1]


def is_allowed_college_email(email: str, allowed_domains: list[str]) -> bool:
    """Check whether `email` belongs to one of the configured college domains.

    Matches exact domain (e.g. `university.edu`) or subdomains (e.g. `cs.university.edu`).
    """
    domain = extract_email_domain(email)
    normalized_allowed = [d.strip().lower().lstrip("@") for d in allowed_domains if d.strip()]
    if not normalized_allowed:
        return True
    return any(domain == allowed or domain.endswith(f".{allowed}") for allowed in normalized_allowed)


def validate_college_email_or_raise(email: str, settings: Settings) -> str:
    """Validate email against allowed college domains if enforcement is enabled."""
    normalized = email.strip().lower()
    if settings.enforce_allowed_email_domains and not is_allowed_college_email(
        normalized, settings.allowed_email_domains
    ):
        allowed_display = ", ".join(settings.allowed_email_domains)
        raise ValidationDomainError(
            f"Registration is restricted to approved college email domains ({allowed_display}).",
            error_code="invalid_email_domain",
        )
    return normalized


class JWTVerifier:
    """Verifies Supabase-issued JWTs using HS256 secret or asymmetric JWKS."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwk_client: PyJWKClient | None = None

    def _get_verification_key(self, token: str) -> str | Any:
        algorithms = self._settings.supabase_jwt_algorithms
        uses_symmetric = any(alg.startswith("HS") for alg in algorithms)

        if uses_symmetric:
            if not self._settings.supabase_jwt_secret:
                raise ServiceUnavailableError(
                    "JWT verification secret (SUPABASE_JWT_SECRET) is not configured.",
                    error_code="jwt_not_configured",
                )
            return self._settings.supabase_jwt_secret

        jwks_url = self._settings.effective_jwks_url
        if not jwks_url:
            raise ServiceUnavailableError(
                "JWKS URL (SUPABASE_JWKS_URL or SUPABASE_URL) is not configured.",
                error_code="jwks_not_configured",
            )
        if self._jwk_client is None:
            self._jwk_client = PyJWKClient(jwks_url)
        try:
            signing_key = self._jwk_client.get_signing_key_from_jwt(token)
            return signing_key.key
        except Exception as exc:
            raise AuthenticationError(
                "Unable to resolve signing key for token.",
                error_code="invalid_token_key",
            ) from exc

    def verify(self, token: str) -> TokenPayload:
        """Decode and cryptographically verify a Bearer JWT access token."""
        if not token or not token.strip():
            raise AuthenticationError("Missing authentication token.", error_code="missing_token")

        clean_token = token.strip()
        key = self._get_verification_key(clean_token)

        decode_options: dict[str, Any] = {
            "require": ["sub", "exp"],
            "verify_aud": bool(self._settings.supabase_jwt_audience),
            "verify_iss": bool(self._settings.effective_jwt_issuer),
        }

        try:
            claims: dict[str, Any] = jwt.decode(
                clean_token,
                key,
                algorithms=self._settings.supabase_jwt_algorithms,
                audience=self._settings.supabase_jwt_audience or None,
                issuer=self._settings.effective_jwt_issuer,
                leeway=self._settings.jwt_leeway_seconds,
                options=decode_options,
            )
        except ExpiredSignatureError as exc:
            raise AuthenticationError("Authentication token has expired.", error_code="token_expired") from exc
        except InvalidAudienceError as exc:
            raise AuthenticationError("Authentication token has an invalid audience.", error_code="invalid_audience") from exc
        except InvalidIssuerError as exc:
            raise AuthenticationError("Authentication token has an invalid issuer.", error_code="invalid_issuer") from exc
        except InvalidTokenError as exc:
            raise AuthenticationError("Invalid authentication token.", error_code="invalid_token") from exc

        app_metadata = claims.get("app_metadata") or {}
        user_metadata = claims.get("user_metadata") or {}
        if not isinstance(app_metadata, dict):
            app_metadata = {}
        if not isinstance(user_metadata, dict):
            user_metadata = {}

        # Role resolution prioritizes server-controlled `app_metadata.role` over raw claims.
        resolved_role = app_metadata.get("role") or claims.get("user_role")

        email_verified = bool(
            claims.get("email_verified")
            or app_metadata.get("email_verified")
            or user_metadata.get("email_verified")
            or claims.get("email_confirmed_at")
        )

        return TokenPayload(
            sub=str(claims["sub"]),
            email=claims.get("email"),
            role=str(resolved_role) if resolved_role else None,
            app_metadata=app_metadata,
            user_metadata=user_metadata,
            email_verified=email_verified,
            session_id=claims.get("session_id"),
            exp=claims.get("exp"),
            iat=claims.get("iat"),
            raw_claims=claims,
        )
