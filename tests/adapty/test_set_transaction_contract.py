"""What setTransaction is sent for a subscription period: Adapty's rules on fields that depend on each other."""
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from adapters.adapty.client import AdaptyClient
from adapters.adapty.models import SubscriptionTerms
from tests.fakes.catalog import STARS_PRODUCT

ENDS = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


def terms(**fields) -> SubscriptionTerms:
    values = dict(original_transaction_id="tx-1", originally_purchased_at=ENDS - timedelta(days=30), expires_at=ENDS,
                  renews=True)
    values.update(fields)
    return SubscriptionTerms(**values)


async def sent_body(subscription: SubscriptionTerms) -> dict:
    """The JSON body the client posts for one subscription period."""
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": {"profile_id": "p", "app_id": "a", "total_revenue_usd": 0}})

    client = AdaptyClient(secret_key="test", environment="Sandbox")
    client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    await client.set_transaction(
        customer_user_id="u-1", store="telegram_stars", store_product_id=STARS_PRODUCT.stores.custom_store,
        store_transaction_id="tx-1", price_value=STARS_PRODUCT.price_usd, price_currency="USD",
        purchased_at=ENDS - timedelta(days=30),
        subscription=subscription,
    )
    (body,) = bodies
    return body


@pytest.mark.asyncio
async def test_a_grace_period_is_never_sent_without_a_billing_issue():
    body = await sent_body(terms(grace_period_expires_at=ENDS + timedelta(hours=24)))
    assert "grace_period_expires_at" not in body
    assert "billing_issue_detected_at" not in body


@pytest.mark.asyncio
async def test_a_grace_period_is_sent_with_its_billing_issue():
    body = await sent_body(terms(renews=False, billing_issue_detected_at=ENDS,
                                 grace_period_expires_at=ENDS + timedelta(hours=24)))
    assert body["billing_issue_detected_at"] == "2026-11-15T12:00:00Z"
    assert body["grace_period_expires_at"] == "2026-11-16T12:00:00Z"


@pytest.mark.asyncio
async def test_a_renewing_period_is_a_subscription_with_its_renew_status():
    body = await sent_body(terms())
    assert body["purchase_type"] == "subscription"
    assert body["renew_status"] is True
    assert body["expires_at"] == "2026-11-15T12:00:00Z"
    assert body["store_original_transaction_id"] == "tx-1"


def test_the_terms_of_every_renewal_state_follow_the_rule():
    from tests.telegram.telegram_fakes import make_charge
    from usecases.api.subscription.telegram_stars.registration import charge_terms
    charge = make_charge(access_until=ENDS, adapty_purchase_type="subscription")
    for renews, billing_issue in ((True, None), (False, None), (False, ENDS)):
        period = charge_terms(charge, renews, renew_status_changed_at=ENDS, billing_issue_detected_at=billing_issue)
        assert (period.grace_period_expires_at is not None) is (period.billing_issue_detected_at is not None)
