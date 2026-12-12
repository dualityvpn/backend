"""Validation errors of sign up, login and change password reach the client as a 400 JSON body, never a 500.

These go through the application's own exception handlers (application/web/prepare.py).
"""
import json
import logging
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


from application.web.prepare import get_application
from application.web.endpoints import auth as auth_endpoints
from application.web.endpoints import profile as profile_endpoints
from application.web.endpoints import subscription as subscription_endpoints
from model.account import UserAccount
from sdk.web.dependencies import get_location_info
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.profile.edit.password.usecase import ChangePasswordUseCase

CURRENT_PASSWORD = "Current-pass-1"


@pytest.fixture(scope="module")
def client() -> TestClient:
    # The routers are registered at start-up, which needs the databases; only these are added here.
    # The logging set-up writes to the server's log files.
    with patch("application.setup.logging.__setup_logging__"):
        app = get_application()
    app.include_router(auth_endpoints.router_v1)
    app.include_router(profile_endpoints.router_v1)
    app.include_router(subscription_endpoints.router_v1)
    return TestClient(app, raise_server_exceptions=False)


def sign_up(client: TestClient, email: str, password: str):
    return client.post("/v1/auth/signUp", json={
        "email": email,
        "password": password,
        "is_accepted_tos": True,
        "is_accepted_privacy_policy": True,
    })


def first_error(response) -> dict:
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/json"
    return response.json()["errors"][0]


class TestSignUpValidation:

    def test_short_password_is_a_400(self, client):
        error = first_error(sign_up(client, "new@example.com", "Short-1"))
        assert error["detail"] == "Password must be at least 8 characters"
        assert "Short-1" not in json.dumps(error)

    def test_too_long_password_is_a_400(self, client):
        error = first_error(sign_up(client, "new@example.com", "€" * 25))
        assert error["detail"] == "Password is too long"

    def test_invalid_email_is_a_400(self, client):
        error = first_error(sign_up(client, "not-an-email", "Signup-pass-1"))
        assert error["detail"] == "Invalid email"


class TestRequestValidation:
    """FastAPI rejects these before the endpoint runs."""

    def test_login_without_password_is_a_400(self, client):
        response = client.post("/v1/auth/login", data={"username": "owner@example.com", "passwd": "Login-pass-1"})
        error = first_error(response)
        assert error["code"] == 40002
        assert error["detail"] == "Field required"
        assert error["meta"]["errors"][0]["loc"] == ["body", "password"]
        assert "input" not in error["meta"]["errors"][0]
        assert "Login-pass-1" not in response.text
        assert "File " not in response.text

    def test_sign_up_with_wrong_type_is_a_400(self, client):
        response = client.post("/v1/auth/signUp", json={
            "email": "new@example.com",
            "password": ["Signup-pass-1"],
            "is_accepted_tos": True,
            "is_accepted_privacy_policy": True,
        })
        error = first_error(response)
        assert error["code"] == 40002
        assert error["detail"] == "Input should be a valid string"
        assert error["meta"]["errors"][0]["loc"] == ["body", "password"]
        assert "input" not in error["meta"]["errors"][0]
        assert "ctx" not in error["meta"]["errors"][0]
        assert "Signup-pass-1" not in response.text
        assert "File " not in response.text

    def test_subscription_token_is_not_logged(self, client, caplog):
        token = "s" * 43
        client.app.dependency_overrides[get_location_info] = lambda: None
        client.app.dependency_overrides[subscription_endpoints.subscription_rate_limiter] = lambda: None
        try:
            with caplog.at_level(logging.WARNING, logger="application.web.prepare"):
                response = client.get(f"/v1/sub/{token}", params={"bridge": "maybe"})
        finally:
            client.app.dependency_overrides.clear()
        error = first_error(response)
        assert error["meta"]["errors"][0]["loc"] == ["query", "bridge"]
        assert "/v1/sub/***" in caplog.text
        assert token not in caplog.text


class TestChangePasswordValidation:

    def test_wrong_current_password_is_a_400(self, client):
        user = UserAccount.new(
            email="owner@example.com",
            plain_password=CURRENT_PASSWORD,
            is_accepted_tos=True,
            is_accepted_privacy_policy=True,
            must_complete_challenge=False,
        )
        token: str = BaseAuthUseCase.create_access_token(user.uuid, scopes=BaseAuthUseCase().user_granted_scopes)
        with patch.object(ChangePasswordUseCase, "find_user", new=AsyncMock(return_value=user)), \
                patch.object(ChangePasswordUseCase, "update_user", new=AsyncMock()) as update_user:
            response = client.patch(
                "/v1/profile/settings/password",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "current_password": "Wrong-pass-1",
                    "new_password": "New-pass-2026",
                    "confirm_password": "New-pass-2026",
                },
            )
        error = first_error(response)
        assert error["detail"] == "Invalid current password"
        update_user.assert_not_awaited()
