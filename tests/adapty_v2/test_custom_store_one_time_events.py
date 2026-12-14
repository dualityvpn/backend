"""
The `non_subscription_purchase` (and its refund) Adapty sends next to
`access_level_updated` for a custom-store transaction (Telegram Stars,
a payment method). Production case, 14 Oct 2026: the purchase event of a simulated
Stars payment was answered non-2xx ("Sending failed" in Adapty, retried for ever).

The event properties below are the production payload exactly as Adapty showed
them; the body is wrapped the way Adapty posts it. It goes through the real
webhook use case (validation, deduplication, processors) with only the outbound
I/O replaced.
"""
import copy
from unittest.mock import AsyncMock
from uuid import UUID

from datetime import datetime as _datetime, timedelta as _timedelta, timezone as _timezone
# The end of the paid period: a date ahead of the run. A fixed date here turned the suite red
# on the day it passed ("Subscription expiration date must be in the future").
PERIOD_END = (_datetime.now(_timezone.utc) + _timedelta(days=30)).replace(microsecond=0)
PERIOD_END_TEXT = PERIOD_END.strftime("%Y-%m-%dT%H:%M:%S.000000+0000")

import pytest

from tests.route_listing import route_paths


from tests.adapty_v2.lifetime_matrix import Env, TrafficState
from tests.fakes.accounts import Accounts
from tests.fakes.catalog import PAYMENT_METHOD_STORE, STARS_PRODUCT
from tests.fakes.mongo import FakeDatabase
from adapters.adapty.event import EventModel
from model.account.account import ProfileTier
from usecases.api.subscription.adapty_v2 import ProcessAdaptyEventV2Request
from usecases.api.subscription.adapty_v2 import processor as processor_module

CUSTOMER = UUID("00000000-0000-4000-8000-000000000012")

PRODUCTION_PROPERTIES = {
    "store": "telegram_stars", "currency": "USD", "price_usd": STARS_PRODUCT.price_usd,
    "profile_id": "00000000-0000-4000-8000-000000000013", "environment": "Production",
    "price_local": STARS_PRODUCT.price_usd, "proceeds_usd": STARS_PRODUCT.price_usd,
    "purchase_date": "2026-10-14T17:46:25.000000+0000", "store_country": "US",
    "event_datetime": "2026-10-14T17:46:25.000000+0000", "proceeds_local": STARS_PRODUCT.price_usd, "tax_amount_usd": 0,
    "transaction_id": "stxSIM0000000001", "net_revenue_usd": STARS_PRODUCT.price_usd,
    "profile_event_id": "00000000-0000-4000-8000-000000000014", "tax_amount_local": 0,
    "net_revenue_local": STARS_PRODUCT.price_usd,
    "vendor_product_id": STARS_PRODUCT.stores.custom_store, "original_price_usd": STARS_PRODUCT.price_usd,
    "discount_amount_usd": 0, "consecutive_payments": 1, "original_price_local": STARS_PRODUCT.price_usd,
    "discount_amount_local": 0,
    "rate_after_first_year": False, "original_purchase_date": "2026-10-14T17:46:25.000000+0000",
    "original_transaction_id": "stxSIM0000000001", "subscription_expires_at": PERIOD_END_TEXT,
    "profile_has_access_level": True, "profile_total_revenue_usd": STARS_PRODUCT.price_usd,
}


def adapty_body(event_type: str, **overrides) -> dict:
    """The webhook body as Adapty posts it (see the payment method's event in test_adapty_webhook_events)."""
    return {
        "idfa": "", "idfv": "", "email": None, "event_type": event_type,
        "profile_id": PRODUCTION_PROPERTIES["profile_id"], "user_agent": None, "attributions": {},
        "advertising_id": None, "event_datetime": "2026-10-14T17:46:26.166131+0000",
        "integration_ids": {}, "user_attributes": {}, "customer_user_id": str(CUSTOMER),
        "event_properties": {**copy.deepcopy(PRODUCTION_PROPERTIES), **overrides},
        "event_api_version": 1, "profile_install_datetime": "2026-10-14T17:40:00.000000+0000",
        "profiles_sharing_access_level": None,
    }


async def post(monkeypatch, body: dict, user=None):
    """Run the body through the webhook use case; returns (response, env)."""
    env = Env(monkeypatch, user or Accounts.with_tier(uuid=CUSTOMER), TrafficState())
    monkeypatch.setattr(processor_module, "get_herald", lambda: AsyncMock())
    use_case = processor_module.ProcessAdaptyEventV2UseCase()
    use_case.deduplication_service = AsyncMock()
    use_case.deduplication_service.is_duplicate = AsyncMock(return_value=False)
    use_case._apply_referral_logic = AsyncMock()
    use_case._record_partner_sale = AsyncMock()
    use_case._send_notifications = AsyncMock()
    request = ProcessAdaptyEventV2Request(event=EventModel.model_validate(body))
    return await use_case.execute(request), env


@pytest.mark.asyncio
@pytest.mark.parametrize("store", ["telegram_stars", PAYMENT_METHOD_STORE, "voucher"])
class TestTheOneTimePurchaseEventOfACustomStore:

    async def test_it_is_acknowledged_and_changes_nothing(self, monkeypatch, store):
        response, env = await post(monkeypatch, adapty_body("non_subscription_purchase", store=store))
        assert not response.errors, response.errors
        assert response.value.success is True
        assert env.store.doc["tier"]["tier"] == ProfileTier.FREE.value and env.store.writes == 0
        assert env.traffic.snapshot() == TrafficState().snapshot()

    async def test_it_does_not_touch_the_subscription_access_level_updated_wrote(self, monkeypatch, store):
        from datetime import datetime, timezone
        until = PERIOD_END
        user = Accounts.with_tier(uuid=CUSTOMER, tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        response, env = await post(monkeypatch, adapty_body("non_subscription_purchase", store=store), user)
        assert not response.errors, response.errors
        assert env.store.doc["tier"]["tier"] == ProfileTier.SUBSCRIPTION.value and env.store.writes == 0

    async def test_its_refund_is_acknowledged(self, monkeypatch, store):
        response, env = await post(monkeypatch, adapty_body(
            "non_subscription_purchase_refunded", store=store, cancellation_reason="refund",
        ))
        assert not response.errors, response.errors
        assert response.value.success is True


@pytest.mark.asyncio
class TestThroughTheWebhookEndpoint:
    """
    POST /v2/payment/event/adapty as Adapty posts it, with deduplication on (an
    in-memory collection). Adapty sends both webhooks of one purchase with the
    same profile_event_id; the second used to be rejected as a duplicate (422,
    "Sending failed" in Adapty).
    """

    @staticmethod
    def client(monkeypatch, user=None):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from application.web.endpoints import payments as endpoints
        from usecases.api.subscription.adapty_v2.validators import deduplication
        env = Env(monkeypatch, user or Accounts.with_tier(uuid=CUSTOMER), TrafficState())
        database = FakeDatabase()
        monkeypatch.setattr(endpoints, "get_db_gateway", lambda **_: database)
        monkeypatch.setattr(deduplication, "get_db_gateway", lambda **_: database)
        monkeypatch.setattr(processor_module, "get_herald", lambda: AsyncMock())
        monkeypatch.setattr(processor_module.ProcessAdaptyEventV2UseCase, "_apply_referral_logic", AsyncMock())
        monkeypatch.setattr(processor_module.ProcessAdaptyEventV2UseCase, "_record_partner_sale", AsyncMock())
        from usecases.api.subscription.adapty_v2.events import external_stores
        from usecases.api.subscription.adapty_purchase import RecordedPurchase
        from datetime import datetime, timezone
        expires = PERIOD_END
        monkeypatch.setattr(external_stores, "recorded_purchase", AsyncMock(return_value=RecordedPurchase("basic", expires)))
        app = FastAPI()
        app.include_router(endpoints.router_v2)
        app.dependency_overrides[endpoints.validate_auth] = lambda: None
        path = next(path for path in route_paths(app.routes) if path.endswith("/event/adapty"))
        return TestClient(app), path, env, database

    @pytest.mark.parametrize("store", ["telegram_stars", PAYMENT_METHOD_STORE, "voucher"])
    async def test_both_webhooks_of_one_purchase_are_answered_200(self, monkeypatch, store):
        client, path, env, database = self.client(monkeypatch)
        granted = client.post(path, json=adapty_body(
            "access_level_updated", store=store, access_level_id="basic", is_active=True,
            expires_at=PERIOD_END_TEXT,
        ))
        assert granted.status_code == 200, granted.text
        tier_after_grant = env.tier_doc()
        assert tier_after_grant["tier"] == ProfileTier.SUBSCRIPTION.value

        purchase = client.post(path, json=adapty_body("non_subscription_purchase", store=store))
        assert purchase.status_code == 200, purchase.text
        assert env.tier_doc() == tier_after_grant, "the purchase event changes nothing"

        refund = client.post(path, json=adapty_body(
            "non_subscription_purchase_refunded", store=store, cancellation_reason="refund",
        ))
        assert refund.status_code == 200, refund.text
        assert env.tier_doc()["tier"] == ProfileTier.FREE.value, "the refund of this purchase ends its tier"

    async def test_the_same_webhook_delivered_again_is_still_a_duplicate(self, monkeypatch):
        client, path, env, database = self.client(monkeypatch)
        body = adapty_body("non_subscription_purchase")
        assert client.post(path, json=body).status_code == 200
        again = client.post(path, json=body)
        assert "already been processed" in again.text
        assert len(database["adapty_processed_events"].docs) == 1
