"""Lazy, mockable Supabase Auth client wrapper.

Keeping Supabase SDK access behind this wrapper prevents import-time crashes
when credentials are absent and allows clean unit-test mocking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError


@dataclass
class SupabaseAuthResult:
    """Normalized container for Supabase Auth responses."""

    user: dict[str, Any] | None = None
    session: dict[str, Any] | None = None


class SupabaseAuthProvider(Protocol):
    """Interface implemented by the live Supabase client and test doubles."""

    def sign_up(
        self,
        *,
        email: str,
        password: str,
        metadata: dict[str, Any] | None = None,
        email_redirect_to: str | None = None,
    ) -> SupabaseAuthResult: ...

    def sign_in_with_password(self, *, email: str, password: str) -> SupabaseAuthResult: ...

    def sign_out(self, *, access_token: str | None = None) -> None: ...

    def refresh_session(self, *, refresh_token: str) -> SupabaseAuthResult: ...

    def get_user(self, *, access_token: str) -> dict[str, Any] | None: ...

    def reset_password_for_email(self, *, email: str, redirect_to: str | None = None) -> None: ...

    def update_user_password(self, *, access_token: str, new_password: str) -> dict[str, Any] | None: ...

    def resend_verification_email(self, *, email: str, email_redirect_to: str | None = None) -> None: ...


def _to_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "__dict__"):
        return dict(obj.__dict__)
    return None


class SupabaseClientAdapter:
    """Production adapter around the official `supabase-py` SDK."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if not self._settings.supabase_url or not self._settings.supabase_anon_key:
            raise ServiceUnavailableError(
                "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.",
                error_code="supabase_not_configured",
            )
        if self._client is None:
            try:
                from supabase import create_client
            except ImportError as exc:
                raise ServiceUnavailableError(
                    "The `supabase` Python package is not installed.",
                    error_code="supabase_sdk_missing",
                ) from exc
            self._client = create_client(
                self._settings.supabase_url,
                self._settings.supabase_anon_key,
            )
        return self._client

    def _create_scoped_client(self, access_token: str) -> Any:
        """Create a short-lived client scoped with a caller's Bearer token."""
        if not self._settings.supabase_url or not self._settings.supabase_anon_key:
            raise ServiceUnavailableError(
                "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.",
                error_code="supabase_not_configured",
            )
        try:
            from supabase import create_client
        except ImportError as exc:
            raise ServiceUnavailableError(
                "The `supabase` Python package is not installed.",
                error_code="supabase_sdk_missing",
            ) from exc
        client = create_client(self._settings.supabase_url, self._settings.supabase_anon_key)
        client.postgrest.auth(access_token)
        return client

    def sign_up(
        self,
        *,
        email: str,
        password: str,
        metadata: dict[str, Any] | None = None,
        email_redirect_to: str | None = None,
    ) -> SupabaseAuthResult:
        client = self._get_client()
        options: dict[str, Any] = {}
        if metadata:
            options["data"] = metadata
        if email_redirect_to:
            options["email_redirect_to"] = email_redirect_to
        payload: dict[str, Any] = {"email": email, "password": password}
        if options:
            payload["options"] = options
        response = client.auth.sign_up(payload)
        return SupabaseAuthResult(user=_to_dict(response.user), session=_to_dict(response.session))

    def sign_in_with_password(self, *, email: str, password: str) -> SupabaseAuthResult:
        client = self._get_client()
        response = client.auth.sign_in_with_password({"email": email, "password": password})
        return SupabaseAuthResult(user=_to_dict(response.user), session=_to_dict(response.session))

    def sign_out(self, *, access_token: str | None = None) -> None:
        client = self._get_client()
        if access_token:
            scoped = self._create_scoped_client(access_token)
            scoped.auth.sign_out()
            return
        client.auth.sign_out()

    def refresh_session(self, *, refresh_token: str) -> SupabaseAuthResult:
        client = self._get_client()
        response = client.auth.refresh_session(refresh_token)
        return SupabaseAuthResult(user=_to_dict(response.user), session=_to_dict(response.session))

    def get_user(self, *, access_token: str) -> dict[str, Any] | None:
        client = self._get_client()
        response = client.auth.get_user(access_token)
        return _to_dict(getattr(response, "user", None))

    def reset_password_for_email(self, *, email: str, redirect_to: str | None = None) -> None:
        client = self._get_client()
        options: dict[str, Any] = {}
        if redirect_to:
            options["redirect_to"] = redirect_to
        client.auth.reset_password_for_email(email, options)

    def update_user_password(self, *, access_token: str, new_password: str) -> dict[str, Any] | None:
        # Standard GoTrue password update requires an authenticated user session.
        # Use an isolated client so we never mutate shared client session state.
        scoped = self._create_scoped_client(access_token)
        scoped.auth.set_session(access_token, "")
        updated = scoped.auth.update_user({"password": new_password})
        return _to_dict(getattr(updated, "user", None))

    def resend_verification_email(self, *, email: str, email_redirect_to: str | None = None) -> None:
        client = self._get_client()
        payload: dict[str, Any] = {"type": "signup", "email": email}
        if email_redirect_to:
            payload["options"] = {"email_redirect_to": email_redirect_to}
        client.auth.resend(payload)
