"""
The payment methods of the catalogue outside the stores and Stripe: the price list, the start of a payment, and the
providers a package installs. No method, product or price is a literal: they are read from the catalogue in use.
"""
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from tests.route_listing import route_paths
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.subscription.payment_methods import providers as providers_module
from usecases.api.subscription.payment_methods.exceptions import PaymentMethodNotSold, PaymentMethodUnavailable
from usecases.api.subscription.payment_methods.methods import ListPaymentMethodsUseCase, StartExternalPaymentUseCase
from usecases.api.subscription.payment_methods.models import (ListPaymentMethodsRequest, ListPaymentMethodsResponse,
                                                              StartExternalPaymentRequest,
                                                              StartExternalPaymentResponse)
from usecases.api.subscription.payment_methods.providers import PROVIDERS_GROUP, PaymentProviders
from application.web.endpoints import payment_methods as endpoints
from settings import Settings
from tests.fakes.payment_methods import PAYMENT_URL, FakeProvider, a_method, installed, payment_method_environment


class TestPriceList:

    @pytest.mark.asyncio
    async def test_each_method_lists_the_products_it_prices_in_catalogue_order(self):
        with installed():
            response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest(language_code="ru"))

        catalog = InstalledConfig.catalog()
        offers = {offer.method_id: offer for offer in response.value.root}
        for method in InstalledConfig.payment_methods():
            sold = catalog.get_external_products(method.id)
            if not sold:
                assert method.id not in offers
                continue
            offer = offers[method.id]
            assert offer.label == method.label("ru")
            assert [(p.product_id, p.access_level, p.period_months, p.price, p.currency) for p in offer.prices] == [
                (e.config_product_id, e.access_level, e.period_months, e.external_price(method.id).price,
                 e.external_price(method.id).currency) for e in sold]

    @pytest.mark.asyncio
    async def test_a_method_without_a_provider_is_shown_unavailable(self):
        with installed():
            response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest())
        assert response.value.root and not any(offer.available for offer in response.value.root)

    @pytest.mark.asyncio
    async def test_a_method_with_a_provider_is_available(self):
        with installed(MagicMock()):
            response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest())
        assert {offer.method_id: offer.available for offer in response.value.root}[a_method().id] is True

    @pytest.mark.asyncio
    async def test_a_catalogue_without_methods_lists_none(self):
        with patch.object(InstalledConfig, "payment_methods", return_value=()):
            response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest())
        assert response.value.root == []


class TestStartPayment:

    def request(self, product_id: str | None = None) -> StartExternalPaymentRequest:
        method = a_method()
        product = InstalledConfig.catalog().get_external_products(method.id)[0]
        return StartExternalPaymentRequest(user_id=uuid4(), method_id=method.id,
                                           product_id=product_id or product.config_product_id)

    @pytest.mark.asyncio
    async def test_without_a_provider_the_method_is_temporarily_unavailable(self):
        with installed():
            response = await StartExternalPaymentUseCase().execute(self.request())
        assert isinstance(response.get_error(), PaymentMethodUnavailable)
        assert response.get_error().status == 503

    @pytest.mark.asyncio
    async def test_the_provider_gets_the_buyer_the_product_its_price_and_our_reference(self):
        provider = FakeProvider()
        with payment_method_environment(provider) as env:
            request = self.request()
            request.user_id = env.accounts.user.uuid
            response = await StartExternalPaymentUseCase().execute(request)
        assert response.value.payment_url == PAYMENT_URL
        order, = provider.orders
        assert (order.buyer.account_id, order.buyer.email) == (env.accounts.user.uuid, env.accounts.user.email)
        assert order.product.config_product_id == request.product_id
        assert order.price == order.product.external_price(request.method_id)
        payment, = env.payments
        assert (payment.uuid, payment.method_id, payment.external_id, payment.user_id, payment.product_id) == (
            order.reference, request.method_id, "ext-1", request.user_id, request.product_id)
        assert (payment.amount, payment.currency, payment.status.value) == (
            order.price.price, order.price.currency, "PENDING")

    @pytest.mark.asyncio
    async def test_nothing_is_recorded_when_the_provider_does_not_make_the_payment(self):
        provider = FakeProvider()
        provider.checkout = AsyncMock(side_effect=ApplicationError(status=502, message="provider down"))
        with payment_method_environment(provider) as env:
            request = self.request()
            request.user_id = env.accounts.user.uuid
            response = await StartExternalPaymentUseCase().execute(request)
        assert response.get_error().status == 502
        assert env.payments == []

    @pytest.mark.asyncio
    async def test_a_product_the_method_does_not_sell_is_refused(self):
        sold = {e.config_product_id for e in InstalledConfig.catalog().get_external_products(a_method().id)}
        unsold = next(p.id for p in InstalledConfig.products() if p.id not in sold)
        with installed(MagicMock()):
            response = await StartExternalPaymentUseCase().execute(self.request(product_id=unsold))
        assert isinstance(response.get_error(), PaymentMethodNotSold)


class TestProviders:

    @staticmethod
    def entry_point(name: str, factory) -> MagicMock:
        entry_point = MagicMock()
        entry_point.name = name
        entry_point.load.return_value = factory
        return entry_point

    def test_a_method_is_taken_by_the_installed_provider_its_settings_bind_it_to(self):
        provider = object()
        made = MagicMock(return_value=provider)
        bindings = {"a_method": {"provider": "a_provider", "settings": {"key": "fake-value"}}}
        with patch.object(providers_module, "entry_points", return_value=[self.entry_point("a_provider", made)]) as found, \
                patch.object(Settings, "PAYMENT_METHODS", bindings):
            assert PaymentProviders.load() == {"a_method": provider}
        assert found.call_args.kwargs == {"group": PROVIDERS_GROUP}
        made.assert_called_once_with("a_method", {"key": "fake-value"})

    def test_an_installed_provider_no_method_is_bound_to_takes_none(self):
        made = MagicMock()
        with patch.object(providers_module, "entry_points", return_value=[self.entry_point("a_provider", made)]), \
                patch.object(Settings, "PAYMENT_METHODS", {}):
            assert PaymentProviders.load() == {}
        made.assert_not_called()

    def test_a_method_bound_to_a_provider_not_installed_is_unavailable(self, caplog):
        with patch.object(providers_module, "entry_points", return_value=[]), \
                patch.object(Settings, "PAYMENT_METHODS", {"a_method": {"provider": "a_provider"}}):
            assert PaymentProviders.load() == {}
        assert "a_method" in caplog.text and "not installed" in caplog.text

    def test_an_unreadable_binding_leaves_the_method_unavailable(self, caplog):
        with patch.object(providers_module, "entry_points", return_value=[]), \
                patch.object(Settings, "PAYMENT_METHODS", {"a_method": {"settings": {}}}):
            assert PaymentProviders.load() == {}
        assert "a_method" in caplog.text and "not readable" in caplog.text

    def test_a_provider_that_does_not_load_leaves_its_method_unavailable_and_its_settings_unlogged(self, caplog):
        broken = MagicMock(side_effect=ValueError("secret fake-value is wrong"))
        with patch.object(providers_module, "entry_points", return_value=[self.entry_point("a_provider", broken)]), \
                patch.object(Settings, "PAYMENT_METHODS", {"a_method": {"provider": "a_provider",
                                                                        "settings": {"key": "fake-value"}}}):
            assert PaymentProviders.load() == {}
        assert "a_method" in caplog.text and "ValueError" in caplog.text
        assert "fake-value" not in caplog.text


class TestEndpoints:

    @pytest.fixture
    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(endpoints.router_v1)
        return TestClient(app)

    @staticmethod
    def bearer() -> dict:
        token = BaseAuthUseCase.create_access_token(uuid4(), BaseAuthUseCase().user_granted_scopes)
        return {"Authorization": f"Bearer {token}"}

    def test_the_routes_are_the_list_the_checkout_and_the_callback(self, client):
        paths = sorted(path for path in route_paths(client.app.routes) if path.startswith("/v1/payments/"))
        assert paths == ["/v1/payments/methods", "/v1/payments/methods/{method_id}/callback",
                         "/v1/payments/methods/{method_id}/checkout"]

    def test_both_need_a_login(self, client):
        assert client.get("/v1/payments/methods").status_code == 401
        assert client.post("/v1/payments/methods/a_method/checkout", json={"product_id": "x"}).status_code == 401

    def test_the_list_is_in_the_language_asked_for(self, client):
        execute = AsyncMock(return_value=BaseUseCaseResponse(ListPaymentMethodsResponse([])))
        with patch.object(endpoints.ListPaymentMethodsUseCase, "execute", new=execute):
            response = client.get("/v1/payments/methods?language=ru", headers=self.bearer())
        assert response.status_code == 200 and response.json()["data"] == []
        assert execute.await_args.args[0].language_code == "ru"

    def test_the_checkout_of_an_unavailable_method_answers_503(self, client):
        method = a_method()
        product = InstalledConfig.catalog().get_external_products(method.id)[0]
        with installed():
            response = client.post(f"/v1/payments/methods/{method.id}/checkout",
                                   json={"product_id": product.config_product_id}, headers=self.bearer())
        assert response.status_code == 503

    def test_the_checkout_answers_the_payment_address(self, client):
        execute = AsyncMock(return_value=BaseUseCaseResponse(StartExternalPaymentResponse(payment_url=PAYMENT_URL)))
        with patch.object(endpoints.StartExternalPaymentUseCase, "execute", new=execute):
            response = client.post("/v1/payments/methods/a_method/checkout", json={"product_id": "p"},
                                   headers=self.bearer())
        assert response.json()["data"] == {"payment_url": PAYMENT_URL}
        request = execute.await_args.args[0]
        assert (request.method_id, request.product_id) == ("a_method", "p")
