"""
The callbacks of a payment method's provider: what each outcome does to the payment, once, in whatever order and
however often the callbacks come, through the use case and through the public route.
"""
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import payment_methods as endpoints
from model.payments.external import ExternalPayment, ExternalPaymentStatus
from sdk.datetimes import add_months, as_utc
from tests.fakes.payment_methods import FakeProvider, a_method, a_product, installed, payment_method_environment
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.subscription.adapty_purchase import recorded_purchase
from usecases.api.subscription.payment_methods.callbacks import ProcessPaymentCallbackUseCase
from usecases.api.subscription.payment_methods.exceptions import PaymentCallbackRefused
from usecases.api.subscription.payment_methods.methods import StartExternalPaymentUseCase
from usecases.api.subscription.payment_methods.models import (ProcessPaymentCallbackRequest,
                                                              StartExternalPaymentRequest)
from usecases.api.subscription.payment_methods.protocol import PaymentNotice, PaymentOutcome
from sdk.usecase import ApplicationError

PAID, NOT_PAID = PaymentOutcome.PAID, PaymentOutcome.NOT_PAID
PARTIALLY_REFUNDED, DISPUTED, REFUNDED = (PaymentOutcome.PARTIALLY_REFUNDED, PaymentOutcome.DISPUTED,
                                          PaymentOutcome.REFUNDED)


class Purchase:
    """One checkout of a_product(a_method()) by the environment's account, and the callbacks about it."""

    def __init__(self, provider: FakeProvider, env):
        self.provider = provider
        self.env = env
        self.method_id = a_method().id

    async def checkout(self) -> "Purchase":
        response = await StartExternalPaymentUseCase().execute(StartExternalPaymentRequest(
            user_id=self.env.accounts.user.uuid, method_id=self.method_id,
            product_id=a_product(self.method_id).config_product_id))
        assert not response.errors, response.errors
        return self

    @property
    def payment(self) -> ExternalPayment:
        payment, = self.env.payments
        return payment

    def notice(self, outcome: PaymentOutcome, **changes) -> PaymentNotice:
        payment = self.payment
        fields = dict(external_id=payment.external_id, reference=payment.uuid, outcome=outcome,
                      amount=payment.amount, currency=payment.currency)
        fields.update(changes)
        return PaymentNotice(**fields)

    async def report(self, outcome: PaymentOutcome, **changes):
        notice = self.notice(outcome, **changes)
        body = uuid4().bytes
        self.provider.notices[body] = notice
        return await ProcessPaymentCallbackUseCase().execute(ProcessPaymentCallbackRequest(
            method_id=self.method_id, headers={"x-test": "1"}, body=body))

    @property
    def adapty_calls(self) -> list[dict]:
        return self.env.adapty.calls


@pytest.fixture
def purchase():
    async def make() -> Purchase:
        return await Purchase(provider, env).checkout()
    provider = FakeProvider()
    with payment_method_environment(provider) as env:
        yield make


class TestPaid:

    @pytest.mark.asyncio
    async def test_a_paid_payment_registers_one_non_renewing_period_in_adapty(self, purchase):
        bought = await purchase()
        response = await bought.report(PAID)
        assert response.value.status == "PAID"
        call, = bought.adapty_calls
        product = a_product(bought.method_id)
        payment = bought.payment
        assert call["store"] == a_method().adapty_store
        assert call["store_product_id"] == product.custom_store_product_id
        assert call["store_transaction_id"] == payment.external_id
        assert (call["price_value"], call["price_currency"]) == (payment.amount, payment.currency)
        assert call["refunded_at"] is None
        terms = call["subscription"]
        assert terms.renews is False
        assert terms.expires_at == add_months(as_utc(payment.paid_at), product.period_months)
        assert as_utc(payment.access_until) == terms.expires_at
        assert payment.adapty_transaction_id == payment.external_id

    @pytest.mark.asyncio
    async def test_a_paid_payment_reported_again_is_granted_once(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        response = await bought.report(PAID)
        assert response.value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_adapty_down_leaves_the_payment_for_the_repeated_callback(self, purchase):
        bought = await purchase()
        bought.env.adapty.fail = ApplicationError(status=503, message="down", error_source="adapty")
        response = await bought.report(PAID)
        assert (response.get_error().status, response.get_error().code) == (503, 17007)
        assert bought.payment.status == ExternalPaymentStatus.PENDING and not bought.payment.is_granted
        assert bought.env.alerts("EXTERNAL_PAYMENT_NOT_REGISTERED")
        bought.env.adapty.fail = None
        assert (await bought.report(PAID)).value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_a_payment_reported_unpaid_then_paid_is_granted(self, purchase):
        bought = await purchase()
        assert (await bought.report(NOT_PAID)).value.status == "FAILED"
        assert bought.adapty_calls == []
        assert (await bought.report(PAID)).value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_pending_changes_nothing_before_or_after_the_payment(self, purchase):
        bought = await purchase()
        assert (await bought.report(PaymentOutcome.PENDING)).value.status == "PENDING"
        assert bought.adapty_calls == []
        await bought.report(PAID)
        assert (await bought.report(PaymentOutcome.PENDING)).value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_unpaid_reported_late_does_not_undo_a_paid_payment(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        assert (await bought.report(NOT_PAID)).value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_the_registered_period_is_found_for_adapty_webhooks(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        recorded = await recorded_purchase(a_method().adapty_store, bought.payment.adapty_transaction_id)
        assert recorded.access_level_id == a_product(bought.method_id).access_level
        assert recorded.access_until == bought.payment.access_until


class TestMismatches:

    @pytest.mark.asyncio
    async def test_a_callback_of_an_unknown_payment_is_answered_404(self, purchase):
        bought = await purchase()
        response = await bought.report(PAID, external_id="unknown")
        assert (response.get_error().status, response.get_error().code) == (404, 17005)
        assert bought.adapty_calls == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("changes", [{"reference": UUID(int=1)}, {"amount": 1.0}, {"currency": "XXX"}])
    async def test_a_callback_that_does_not_match_the_payment_changes_nothing_and_is_alerted(self, purchase, changes):
        bought = await purchase()
        response = await bought.report(PAID, **changes)
        assert (response.get_error().status, response.get_error().code) == (409, 17006)
        assert bought.adapty_calls == [] and bought.payment.status == ExternalPaymentStatus.PENDING
        assert bought.env.alerts("EXTERNAL_PAYMENT_MISMATCH")

    @pytest.mark.asyncio
    async def test_a_callback_without_our_reference_is_matched_by_the_provider_id(self, purchase):
        bought = await purchase()
        assert (await bought.report(PAID, reference=None)).value.status == "PAID"


class TestRefundsAndReviews:

    @pytest.mark.asyncio
    async def test_a_full_refund_is_registered_on_the_same_adapty_transaction(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        response = await bought.report(REFUNDED)
        assert response.value.status == "REFUNDED"
        purchased, refund = bought.adapty_calls
        assert refund["store_transaction_id"] == purchased["store_transaction_id"]
        assert refund["purchased_at"] == purchased["purchased_at"]
        assert refund["refunded_at"] is not None and refund["cancellation_reason"] == "refund"
        assert bought.payment.refunded_amount == bought.payment.amount
        assert bought.env.alerts("EXTERNAL_PAYMENT_REFUNDED")

    @pytest.mark.asyncio
    async def test_after_a_full_refund_nothing_grants_again(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        await bought.report(REFUNDED)
        for outcome in (PAID, REFUNDED, DISPUTED, PARTIALLY_REFUNDED, NOT_PAID):
            assert (await bought.report(outcome)).value.status == "REFUNDED"
        assert len(bought.adapty_calls) == 2

    @pytest.mark.asyncio
    async def test_a_refund_reported_before_the_payment_grants_nothing(self, purchase):
        bought = await purchase()
        assert (await bought.report(REFUNDED)).value.status == "REFUNDED"
        assert (await bought.report(PAID)).value.status == "REFUNDED"
        assert bought.adapty_calls == []

    @pytest.mark.asyncio
    async def test_a_partial_refund_keeps_the_access_and_each_new_one_is_alerted(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        part = bought.payment.amount / 4
        assert (await bought.report(PARTIALLY_REFUNDED, refunded_amount=part)).value.status == "PARTIALLY_REFUNDED"
        await bought.report(PARTIALLY_REFUNDED, refunded_amount=part)
        await bought.report(PARTIALLY_REFUNDED, refunded_amount=2 * part)
        assert len(bought.adapty_calls) == 1
        assert bought.payment.refunded_amount == 2 * part
        assert len(bought.env.alerts("EXTERNAL_PAYMENT_PARTIALLY_REFUNDED")) == 2

    @pytest.mark.asyncio
    async def test_a_partial_refund_reported_before_the_payment_grants_it_and_the_late_paid_keeps_the_refund(
            self, purchase):
        bought = await purchase()
        await bought.report(PARTIALLY_REFUNDED, refunded_amount=1.0)
        assert (await bought.report(PAID)).value.status == "PARTIALLY_REFUNDED"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_a_review_keeps_the_access_is_alerted_once_and_its_lifting_restores_paid(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        assert (await bought.report(DISPUTED)).value.status == "DISPUTED"
        await bought.report(DISPUTED)
        assert len(bought.env.alerts("EXTERNAL_PAYMENT_DISPUTED")) == 1
        assert (await bought.report(PAID)).value.status == "PAID"
        assert len(bought.adapty_calls) == 1

    @pytest.mark.asyncio
    async def test_a_review_ending_in_a_refund_takes_the_access_back(self, purchase):
        bought = await purchase()
        await bought.report(PAID)
        await bought.report(DISPUTED)
        assert (await bought.report(REFUNDED)).value.status == "REFUNDED"
        assert bought.adapty_calls[-1]["refunded_at"] is not None


class TestRoute:

    @pytest.fixture
    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(endpoints.router_v1)
        return TestClient(app)

    def test_a_method_without_a_provider_has_no_callback(self, client):
        with installed():
            response = client.post(f"/v1/payments/methods/{a_method().id}/callback", content=b"{}")
        assert response.status_code == 404 and response.json()["errors"][0]["code"] == 17003

    def test_the_provider_gets_the_request_as_it_came_and_its_refusal_is_401(self, client):
        provider = FakeProvider()
        seen = []

        async def refuse(callback):
            seen.append(callback)
            raise PaymentCallbackRefused()
        provider.notice = refuse
        with installed(provider):
            response = client.post(f"/v1/payments/methods/{a_method().id}/callback", content=b'{"a": 1}',
                                   headers={"X-Some-Header": "Value"})
        assert response.status_code == 401
        callback, = seen
        assert callback.body == b'{"a": 1}' and callback.headers["x-some-header"] == "Value"

    def test_checkout_then_callback_through_the_routes(self, client):
        provider = FakeProvider()
        with payment_method_environment(provider) as env:
            method_id = a_method().id
            token = BaseAuthUseCase.create_access_token(env.accounts.user.uuid,
                                                        BaseAuthUseCase().user_granted_scopes)
            response = client.post(f"/v1/payments/methods/{method_id}/checkout",
                                   json={"product_id": a_product(method_id).config_product_id},
                                   headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == 200
            payment, = env.payments
            provider.notices[b"paid"] = PaymentNotice(external_id=payment.external_id, reference=payment.uuid,
                                                      outcome=PAID, amount=payment.amount, currency=payment.currency)
            for _ in range(2):
                response = client.post(f"/v1/payments/methods/{method_id}/callback", content=b"paid")
                assert response.status_code == 200 and response.json()["data"] == {"status": "PAID"}
            assert len(env.adapty.calls) == 1
