"""The webhook's side of partner sales: the typed request from an Adapty event, and a failure that is alerted."""
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from adapters.adapty.event import AdaptyEventType, EventModel
from model.partner import SaleRevenue
from sdk.usecase import ApplicationError, BaseUseCaseResponse
from tests.adapty_v2.adapty_fakes import build_request
from usecases.api.partner.models import PartnerEventKind, RecordPartnerSaleResponse
from usecases.api.subscription.adapty_v2 import processor as processor_module
from usecases.api.subscription.adapty_v2.models.requests import ProcessAdaptyEventV2Request
from usecases.api.subscription.adapty_v2.partner_sale import partner_sale_request

# The amounts of a webhook as Adapty sends them: JSON numbers.
AMOUNTS = {"price_usd": 9.99, "proceeds_usd": 6.99, "net_revenue_usd": 5.8341}


class TestRequest:

    @pytest.mark.parametrize("event_type,kind", [
        (AdaptyEventType.SUBSCRIPTION_STARTED, PartnerEventKind.PURCHASE),
        (AdaptyEventType.TRIAL_CONVERTED, PartnerEventKind.PURCHASE),
        (AdaptyEventType.NON_SUBSCRIPTION_PURCHASE, PartnerEventKind.PURCHASE),
        (AdaptyEventType.SUBSCRIPTION_RENEWED, PartnerEventKind.RENEWAL),
        (AdaptyEventType.SUBSCRIPTION_REFUNDED, PartnerEventKind.REFUND),
        (AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED, PartnerEventKind.REFUND),
    ])
    def test_a_payment_or_refund_webhook_is_a_partner_request(self, event_type, kind):
        user_id = uuid4()
        request = build_request(event_type, user_id, store="app_store", vendor_product_id="p", **AMOUNTS)

        partner = partner_sale_request(request)

        assert (partner.kind, partner.user_id, partner.production) == (kind, user_id, True)
        assert (partner.event_id, partner.event_type) == (request.event_id, event_type.value)
        assert (partner.transaction_id, partner.original_transaction_id) == ("tx_1", "tx_0")
        assert partner.occurred_at == request.event.event_datetime
        assert partner.revenue == SaleRevenue(price_usd=Decimal("9.99"), proceeds_usd=Decimal("6.99"),
                                              net_revenue_usd=Decimal("5.8341"))

    @pytest.mark.parametrize("event_type", [AdaptyEventType.ACCESS_LEVEL_UPDATED, AdaptyEventType.SUBSCRIPTION_EXPIRED,
                                            AdaptyEventType.TRIAL_STARTED])
    def test_any_other_webhook_is_none(self, event_type):
        assert partner_sale_request(build_request(event_type, uuid4(), store="app_store", vendor_product_id="p",
                                                  **AMOUNTS)) is None

    def test_a_sandbox_webhook_is_not_production(self):
        request = build_request(AdaptyEventType.SUBSCRIPTION_STARTED, uuid4(), store="app_store",
                                vendor_product_id="p", environment="Sandbox", **AMOUNTS)

        assert partner_sale_request(request).production is False

    def test_a_webhook_without_its_amounts_has_no_revenue(self):
        request = build_request(AdaptyEventType.SUBSCRIPTION_STARTED, uuid4(), store="app_store",
                                vendor_product_id="p", price_usd=9.99)

        assert partner_sale_request(request).revenue is None

    def test_the_amounts_are_read_from_the_webhook_body(self):
        event = build_request(AdaptyEventType.SUBSCRIPTION_RENEWED, uuid4(), store="play_store",
                              vendor_product_id="p", **AMOUNTS).event.model_dump(mode="json")

        properties = EventModel.model_validate(event).event_properties

        assert (properties.price_usd, properties.proceeds_usd, properties.net_revenue_usd) == (9.99, 6.99, 5.8341)


@pytest.mark.asyncio
class TestWebhook:

    @staticmethod
    def use_case(monkeypatch, outcome: BaseUseCaseResponse) -> tuple[AsyncMock, AsyncMock]:
        execute, alert = AsyncMock(return_value=outcome), AsyncMock()
        monkeypatch.setattr(processor_module.RecordPartnerSaleUseCase, "execute", execute)
        monkeypatch.setattr(processor_module, "alert", alert)
        return execute, alert

    @staticmethod
    def purchase() -> ProcessAdaptyEventV2Request:
        return build_request(AdaptyEventType.SUBSCRIPTION_STARTED, uuid4(), store="app_store",
                             vendor_product_id="p", **AMOUNTS)

    async def test_a_purchase_is_given_to_the_partner_use_case(self, monkeypatch):
        execute, alert = self.use_case(monkeypatch, BaseUseCaseResponse(RecordPartnerSaleResponse()))
        request = self.purchase()

        await processor_module.ProcessAdaptyEventV2UseCase()._record_partner_sale(request)

        (partner,), _ = execute.await_args
        assert partner == partner_sale_request(request)
        alert.assert_not_awaited()

    async def test_a_failure_is_alerted_with_the_event_and_does_not_raise(self, monkeypatch):
        failed = BaseUseCaseResponse()
        failed.add_error(ApplicationError(status=422, message="no revenue"))
        _, alert = self.use_case(monkeypatch, failed)
        request = self.purchase()

        await processor_module.ProcessAdaptyEventV2UseCase()._record_partner_sale(request)

        (_, marker, text), fields = alert.await_args
        assert marker == "PARTNER_SALE_NOT_RECORDED" and request.event_id in text
        assert "no revenue" in fields["error"]

    async def test_any_other_webhook_is_not_given(self, monkeypatch):
        execute, _ = self.use_case(monkeypatch, BaseUseCaseResponse(RecordPartnerSaleResponse()))

        await processor_module.ProcessAdaptyEventV2UseCase()._record_partner_sale(
            build_request(AdaptyEventType.ACCESS_LEVEL_UPDATED, uuid4(), store="app_store", vendor_product_id="p"))

        execute.assert_not_awaited()
