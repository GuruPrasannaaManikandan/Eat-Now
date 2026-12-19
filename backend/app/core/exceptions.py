"""Typed domain/HTTP exceptions and FastAPI exception handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base application exception with HTTP status code and machine-readable code."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        error_code: str = "bad_request",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.headers = headers or {}


class AuthenticationError(AppError):
    """Raised when authentication or token verification fails."""

    def __init__(self, message: str = "Authentication failed.", error_code: str = "unauthorized") -> None:
        super().__init__(
            message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_code=error_code,
            headers={"WWW-Authenticate": "Bearer"},
        )


class ForbiddenError(AppError):
    """Raised when an authenticated user lacks required permissions or role."""

    def __init__(self, message: str = "You do not have permission to perform this action.", error_code: str = "forbidden") -> None:
        super().__init__(message, status_code=status.HTTP_403_FORBIDDEN, error_code=error_code)


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str = "Requested resource not found.", error_code: str = "not_found") -> None:
        super().__init__(message, status_code=status.HTTP_404_NOT_FOUND, error_code=error_code)


class ConflictError(AppError):
    """Raised on duplicate accounts or conflicting state."""

    def __init__(self, message: str = "Resource conflict.", error_code: str = "conflict") -> None:
        super().__init__(message, status_code=status.HTTP_409_CONFLICT, error_code=error_code)


class ValidationDomainError(AppError):
    """Raised when input fails domain rules such as allowed college email domains."""

    def __init__(self, message: str, error_code: str = "validation_error") -> None:
        super().__init__(message, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, error_code=error_code)


class ServiceUnavailableError(AppError):
    """Raised when an external dependency (Supabase or PostgreSQL) is not configured or unreachable."""

    def __init__(self, message: str = "Service temporarily unavailable.", error_code: str = "service_unavailable") -> None:
        super().__init__(message, status_code=status.HTTP_503_SERVICE_UNAVAILABLE, error_code=error_code)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent JSON exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.error_code,
                    "message": exc.message,
                }
            },
            headers=exc.headers,
        )
