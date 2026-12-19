"""Authentication dependency verifying Member 2 JWT tokens.

Claude never receives raw secrets or database credentials, and every tool call
executes under the authenticated user's forwarded Bearer token.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from .config import Settings, get_settings
from .schemas import AuthContext, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def _decode_jwt(token: str, settings: Settings) -> dict:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        if settings.allow_unverified_dev_jwt:
            try:
                return jwt.decode(
                    token,
                    options={"verify_signature": False, "verify_exp": False},
                )
            except jwt.PyJWTError:
                pass
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    """Validate Bearer JWT and return a typed AuthContext."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    payload = _decode_jwt(token, settings)

    user_id = str(payload.get("sub") or payload.get("user_id") or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject (user_id).",
        )

    email = str(payload.get("email") or "")
    raw_role = str(payload.get("role") or UserRole.STUDENT.value)
    try:
        role = UserRole(raw_role)
    except ValueError:
        role = UserRole.STUDENT

    campus_id = payload.get("campus_id")

    return AuthContext(
        user_id=user_id,
        email=email,
        role=role,
        campus_id=str(campus_id) if campus_id else None,
        access_token=token,
    )
