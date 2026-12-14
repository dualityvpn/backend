"""
HTTP surface of the Telegram endpoints: who may call what.

The webhook is opened by Telegram's secret token and by nothing else; there is
no service key any more, and no endpoint takes a Telegram id from a caller.
"""
import base64
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from tests.route_listing import route_paths


from application.web.endpoints import auth as auth_endpoints
from application.web.endpoints import telegram as telegram_endpoints
from model.account import LegalInfo
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.auth.telegram_auth.response import TelegramLoginResponse
from usecases.api.telegram_bot.models import HandleTelegramUpdateResponse
from tests.fakes.catalog import STARS_PRODUCT
from tests.telegram.telegram_fakes import WEBHOOK_SECRET

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"
UPDATE = {"update_id": 1, "message": {"chat": {"id": 5, "type": "private"}, "from": {"id": 5}, "text": "/start"}}


@pytest.fixture
def webhook_secret():
    with patch.object(Settings, "TELEGRAM_WEBHOOK_SECRET", WEBHOOK_SECRET):
        yield WEBHOOK_SECRET


@pytest.fixture
def handle_update():
    """The use case behind the webhook, replaced by a recorder."""
    result = BaseUseCaseResponse(HandleTelegramUpdateResponse(handled="start"))
    with patch.object(telegram_endpoints.HandleTelegramUpdateUseCase, "execute", new=AsyncMock(return_value=result)) as m:
        yield m


class TestWebhookAuth:

    def test_telegrams_secret_token_opens_the_webhook(self, client, webhook_secret, handle_update):
        response = client.post("/v1/telegram/webhook", json=UPDATE, headers={SECRET_HEADER: webhook_secret})
        assert response.status_code == 200
        assert response.content == b""
        assert handle_update.await_args.args[0].update == UPDATE

    def test_no_secret_is_refused(self, client, webhook_secret, handle_update):
        assert client.post("/v1/telegram/webhook", json=UPDATE).status_code == 401
        handle_update.assert_not_awaited()

    @pytest.mark.parametrize("secret", ["wrong", WEBHOOK_SECRET + "x", WEBHOOK_SECRET[:-1], ""])
    def test_a_wrong_secret_is_refused(self, client, webhook_secret, handle_update, secret):
        response = client.post("/v1/telegram/webhook", json=UPDATE, headers={SECRET_HEADER: secret})
        assert response.status_code == 401
        handle_update.assert_not_awaited()

    def test_everything_is_refused_while_the_secret_is_not_configured(self, client, handle_update):
        with patch.object(Settings, "TELEGRAM_WEBHOOK_SECRET", ""):
            for headers in ({}, {SECRET_HEADER: ""}, {SECRET_HEADER: "anything"}):
                assert client.post("/v1/telegram/webhook", json=UPDATE, headers=headers).status_code == 401
        handle_update.assert_not_awaited()

    def test_a_user_token_or_the_admin_credential_is_not_the_secret(self, client, webhook_secret, handle_update):
        token = BaseAuthUseCase.create_access_token(uuid4(), BaseAuthUseCase().user_granted_scopes)
        basic = base64.b64encode(f"{Settings.MANAGEMENT_USER}:{Settings.MANAGEMENT_PASSWORD}".encode()).decode()
        for authorization in (f"Bearer {token}", f"Basic {basic}", f"Bearer {webhook_secret}"):
            response = client.post("/v1/telegram/webhook", json=UPDATE, headers={"Authorization": authorization})
            assert response.status_code == 401
        handle_update.assert_not_awaited()

    def test_an_update_that_must_be_delivered_again_is_answered_with_an_error_and_no_detail(
            self, client, webhook_secret):
        failed = BaseUseCaseResponse.build_from_exception(
            ApplicationError(status=503, message="Grant failed, deliver again: mongo 10.0.0.5 refused")
        )
        with patch.object(telegram_endpoints.HandleTelegramUpdateUseCase, "execute", new=AsyncMock(return_value=failed)):
            response = client.post("/v1/telegram/webhook", json=UPDATE, headers={SECRET_HEADER: webhook_secret})
        assert response.status_code == 503
        assert response.content == b""


class TestPublicRoutes:

    def test_the_telegram_routes_are_the_webhook_and_the_mini_app_endpoints(self, client):
        paths = sorted(path for path in route_paths(client.app.routes) if path.startswith("/v1/telegram/"))
        assert paths == ["/v1/telegram/stars/invoice", "/v1/telegram/stars/products", "/v1/telegram/webhook"]

    def test_the_mini_app_endpoints_refuse_a_request_without_a_token(self, client):
        products = client.get("/v1/telegram/stars/products")
        invoice = client.post("/v1/telegram/stars/invoice", json={"product_id": STARS_PRODUCT.id})
        assert products.status_code == 401
        assert invoice.status_code == 401


class TestLoginEndpoint:

    def test_login_passes_init_data_and_policy_flags_to_the_use_case(self, client):
        result = BaseUseCaseResponse(TelegramLoginResponse(
            user_id=uuid4(), is_new_account=False, legal=LegalInfo(), access_token="a", refresh_token="r",
        ))
        with patch.object(auth_endpoints.TelegramLoginUseCase, "execute", new=AsyncMock(return_value=result)) as m:
            response = client.post("/v1/auth/login/telegram", json={
                "init_data": "query_id=1&hash=2", "is_accepted_tos": True,
            })

        assert response.status_code == 200
        assert response.json()["data"]["access_token"] == "a"
        request = m.await_args.args[0]
        assert request.init_data == "query_id=1&hash=2"
        assert (request.is_accepted_tos, request.is_accepted_privacy_policy) == (True, False)

    def test_login_needs_no_credentials_but_needs_init_data(self, client):
        assert client.post("/v1/auth/login/telegram", json={}).status_code == 422
