"""Tests for secure JWT verification."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import AuthenticationError
from app.core.security import JWTVerifier
from tests.conftest import make_jwt, make_test_settings


def test_jwt_verifier_accepts_valid_token() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(
        sub="user-42",
        email="user42@university.edu",
        role="canteen_staff",
        email_verified=True,
    )
    payload = verifier.verify(token)
    assert payload.sub == "user-42"
    assert payload.email == "user42@university.edu"
    assert payload.role == "canteen_staff"
    assert payload.email_verified is True


def test_jwt_verifier_ignores_spoofed_user_metadata_role() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(
        sub="student-9",
        email="student9@university.edu",
        role="student",
        extra_user_metadata={"role": "super_admin"},
    )
    payload = verifier.verify(token)
    assert payload.role == "student"


def test_jwt_verifier_rejects_expired_token() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(expires_delta=timedelta(minutes=-10))
    with pytest.raises(AuthenticationError) as exc_info:
        verifier.verify(token)
    assert exc_info.value.error_code == "token_expired"


def test_jwt_verifier_rejects_invalid_signature() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(secret="wrong-secret-key-that-is-at-least-32-chars-long")
    with pytest.raises(AuthenticationError) as exc_info:
        verifier.verify(token)
    assert exc_info.value.error_code == "invalid_token"


def test_jwt_verifier_rejects_wrong_audience() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(audience="some-other-audience")
    with pytest.raises(AuthenticationError) as exc_info:
        verifier.verify(token)
    assert exc_info.value.error_code == "invalid_audience"


def test_jwt_verifier_rejects_wrong_issuer() -> None:
    verifier = JWTVerifier(make_test_settings())
    token = make_jwt(issuer="https://evil.example.com/auth/v1")
    with pytest.raises(AuthenticationError) as exc_info:
        verifier.verify(token)
    assert exc_info.value.error_code == "invalid_issuer"


def test_session_endpoint_rejects_missing_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/session")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "missing_token"
