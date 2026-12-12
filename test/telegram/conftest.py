"""Fixtures of the Telegram tests: the HTTP client of the Telegram, auth and subscription endpoints."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import auth as auth_endpoints
from application.web.endpoints import subscription as subscription_endpoints
from application.web.endpoints import telegram as telegram_endpoints


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(telegram_endpoints.webhook_router_v1)
    app.include_router(telegram_endpoints.mini_app_router_v1)
    app.include_router(auth_endpoints.router_v1)
    app.include_router(subscription_endpoints.router_v1)
    app.include_router(subscription_endpoints.profile_router_v1)
    return TestClient(app)
