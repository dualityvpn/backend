"""
Adapty's subscription events for a Telegram Stars subscription (custom store
`telegram_stars`, registered with setTransaction purchase_type "subscription").
The tier follows the period's expiry; an expiry or a refund ends the tier only
while it is still this purchase's, found by the event's transaction id; another
store's subscriber is never touched.
"""
from datetime import datetime, timedelta, timezone

import pytest


from adapters.adapty.event import AdaptyEventType
from tests.fakes.accounts import Accounts
from tests.fakes.catalog import PAYMENT_METHOD_STORE, PREMIUM_YEAR
from model.account.account import ProfileTier
from tests.adapty_v2.test_custom_store_purchase import process
from usecases.api.subscription.adapty_purchase import RecordedPurchase
from usecases.api.subscription.adapty_v2.events.billing_events import BillingEventProcessor
from usecases.api.subscription.adapty_v2.events.subscription_events import SubscriptionEventProcessor

E = AdaptyEventType


def in_days(days: float) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)


def stars_event(monkeypatch, user, event_type, processor, recorded=None, **props):
    return process(monkeypatch, user, "telegram_stars", event_type=event_type, processor=processor,
                   recorded=recorded, **props)


@pytest.mark.asyncio
class TestStartAndRenewal:

    async def test_the_first_period_grants_basic_until_it_ends(self, monkeypatch):
        ends = in_days(30)
        stored, packages, _ = await stars_event(
            monkeypatch, Accounts.with_tier(), E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=ends, transaction_id="stx-1",
        )
        assert (stored.tier.tier, stored.tier.active_until, stored.tier.access_level_id) == (
            ProfileTier.SUBSCRIPTION, ends, "basic")
        assert packages.set_unlimited.await_count == 1

    async def test_a_renewal_moves_the_end_to_the_new_period(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=in_days(1), access_level_id="basic")
        ends = in_days(31)
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_RENEWED, SubscriptionEventProcessor(),
            subscription_expires_at=ends, transaction_id="stx-2",
        )
        assert stored.tier.active_until == ends


@pytest.mark.asyncio
class TestExpiry:

    async def test_the_end_of_this_subscription_ends_the_tier(self, monkeypatch):
        ends = in_days(0)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends, access_level_id="basic")
        stored, packages, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_EXPIRED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", ends), subscription_expires_at=ends, transaction_id="stx-2",
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1

    async def test_an_app_store_subscriber_is_not_affected(self, monkeypatch):
        app_store_until = in_days(300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, processed = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_EXPIRED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", in_days(0)), subscription_expires_at=in_days(0), transaction_id="stx-2",
        )
        assert (stored.tier.tier, stored.tier.active_until) == (ProfileTier.SUBSCRIPTION, app_store_until)
        assert packages.reset_to_default.await_count == 0 and processed.metadata.warnings

    async def test_an_already_expired_period_reported_late_does_not_end_another_stores_tier(self, monkeypatch):
        app_store_until = in_days(300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_RENEWED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", in_days(-1)), subscription_expires_at=in_days(-1),
        )
        assert stored.tier.active_until == app_store_until


@pytest.mark.asyncio
class TestRefund:

    async def test_a_refund_dated_at_the_refund_ends_the_tier_this_period_wrote(self, monkeypatch):
        """As in production: the refund event's expires_at is the refund time, not the period's end."""
        ends = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends, access_level_id="basic")
        stored, packages, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_REFUNDED, BillingEventProcessor(),
            recorded=RecordedPurchase("basic", ends), expires_at=in_days(0), subscription_expires_at=in_days(0),
            cancellation_reason="refund", transaction_id="stx-1",
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1

    async def test_a_refund_does_not_touch_an_app_store_subscriber(self, monkeypatch):
        app_store_until = in_days(300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_REFUNDED, BillingEventProcessor(),
            recorded=RecordedPurchase("basic", in_days(25)), expires_at=in_days(0), cancellation_reason="refund",
        )
        assert stored.tier.active_until == app_store_until and packages.reset_to_default.await_count == 0

    async def test_the_inactive_access_level_of_a_refund_ends_the_tier_this_period_wrote(self, monkeypatch):
        ends = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends, access_level_id="basic")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.ACCESS_LEVEL_UPDATED, None, recorded=RecordedPurchase("basic", ends),
            is_active=False, expires_at=in_days(0), is_refund=True,
        )
        assert stored.tier.tier == ProfileTier.FREE

    async def test_app_store_refunds_are_unchanged(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=in_days(300), access_level_id="premium")
        stored, _, _ = await process(
            monkeypatch, user, "app_store", event_type=E.SUBSCRIPTION_REFUNDED, processor=BillingEventProcessor(),
            vendor_product_id=PREMIUM_YEAR.stores.app_store,
        )
        assert stored.tier.tier == ProfileTier.FREE


@pytest.mark.asyncio
class TestAnotherStoresPlanIsNeverOverwritten:
    """Stars basic monthly, then an App Store premium year: the Stars events must not touch the year."""

    async def test_a_stars_renewal_does_not_shorten_an_app_store_premium_year(self, monkeypatch):
        app_store_until = in_days(300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, processed = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_RENEWED, SubscriptionEventProcessor(),
            subscription_expires_at=in_days(30), transaction_id="stx-2", will_renew=True,
        )
        assert (stored.tier.access_level_id, stored.tier.active_until) == ("premium", app_store_until)
        assert packages.set_unlimited.await_count == 0 and processed.metadata.warnings

    async def test_its_later_expiry_does_not_downgrade_that_user(self, monkeypatch):
        app_store_until = in_days(300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_EXPIRED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", in_days(0)), subscription_expires_at=in_days(0), transaction_id="stx-2",
        )
        assert (stored.tier.tier, stored.tier.active_until) == (ProfileTier.SUBSCRIPTION, app_store_until)
        assert packages.reset_to_default.await_count == 0

    async def test_another_level_ending_sooner_is_not_replaced_either(self, monkeypatch):
        app_store_until = in_days(10)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=in_days(30), transaction_id="stx-1",
        )
        assert (stored.tier.access_level_id, stored.tier.active_until) == ("premium", app_store_until)

    async def test_an_expired_plan_of_another_level_is_replaced(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=in_days(-3), access_level_id="premium")
        ends = in_days(30)
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=ends, transaction_id="stx-1",
        )
        assert (stored.tier.access_level_id, stored.tier.active_until) == ("basic", ends)


@pytest.mark.asyncio
class TestTheRenewalBoundary:

    async def test_a_renewing_period_keeps_the_tier_through_its_grace_period(self, monkeypatch):
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        ends = in_days(30)
        stored, _, _ = await stars_event(
            monkeypatch, Accounts.with_tier(), E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=ends, transaction_id="stx-1", will_renew=True,
        )
        assert stored.tier.active_until == ends + RENEWAL_GRACE

    async def test_a_cancelled_period_ends_on_time(self, monkeypatch):
        ends = in_days(30)
        stored, _, _ = await stars_event(
            monkeypatch, Accounts.with_tier(), E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=ends, transaction_id="stx-1", will_renew=False,
        )
        assert stored.tier.active_until == ends

    async def test_an_expiry_at_the_period_end_leaves_the_tier_running_through_its_grace(self, monkeypatch):
        """Adapty has no grace period for the period (only with a billing issue): our own grace keeps the tier."""
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        ends = in_days(-0.25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends + RENEWAL_GRACE, access_level_id="basic")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_EXPIRED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", ends), subscription_expires_at=ends, transaction_id="stx-1",
        )
        assert stored.tier.tier == ProfileTier.SUBSCRIPTION
        assert stored.tier.active_until == ends + RENEWAL_GRACE

    async def test_its_expiry_still_ends_the_tier_it_wrote_with_the_grace_period(self, monkeypatch):
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        ends = in_days(-2)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends + RENEWAL_GRACE, access_level_id="basic")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_EXPIRED, SubscriptionEventProcessor(),
            recorded=RecordedPurchase("basic", ends), subscription_expires_at=ends, transaction_id="stx-1",
        )
        assert stored.tier.tier == ProfileTier.FREE


@pytest.mark.asyncio
class TestLevels:
    """A different level counts as held only when it ranks higher than the one bought."""

    async def test_premium_bought_with_a_payment_method_on_top_of_app_store_basic_is_applied(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=in_days(200), access_level_id="basic")
        ends = in_days(365)
        stored, _, _ = await process(
            monkeypatch, user, PAYMENT_METHOD_STORE, vendor_product_id=PREMIUM_YEAR.stores.custom_store,
            access_level_id="premium", expires_at=ends,
        )
        assert (stored.tier.access_level_id, stored.tier.active_until) == ("premium", ends)

    async def test_stars_basic_on_top_of_premium_is_ignored_whatever_the_dates(self, monkeypatch):
        premium_until = in_days(5)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=premium_until, access_level_id="premium")
        stored, _, processed = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_STARTED, SubscriptionEventProcessor(),
            subscription_expires_at=in_days(30), transaction_id="stx-1",
        )
        assert (stored.tier.access_level_id, stored.tier.active_until) == ("premium", premium_until)
        assert processed.metadata.warnings


@pytest.mark.asyncio
class TestARefundOfARenewingPeriod:
    """Adapty sends the inactive access level and subscription_refunded; either may come first."""

    async def test_the_inactive_access_level_ends_the_tier_written_with_the_grace(self, monkeypatch):
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        from usecases.api.subscription.adapty_v2.events.access_events import AccessEventProcessor
        ends = in_days(30)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends + RENEWAL_GRACE, access_level_id="basic")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.ACCESS_LEVEL_UPDATED, AccessEventProcessor(), recorded=RecordedPurchase("basic", ends),
            access_level_id="basic", is_active=False, is_refund=True, expires_at=in_days(0), transaction_id="h1",
        )
        assert stored.tier.tier == ProfileTier.FREE

    async def test_subscription_refunded_ends_the_tier_written_with_the_grace(self, monkeypatch):
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        ends = in_days(30)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=ends + RENEWAL_GRACE, access_level_id="basic")
        stored, _, _ = await stars_event(
            monkeypatch, user, E.SUBSCRIPTION_REFUNDED, BillingEventProcessor(),
            recorded=RecordedPurchase("basic", ends), subscription_expires_at=ends, transaction_id="h1",
        )
        assert stored.tier.tier == ProfileTier.FREE

    async def test_the_second_event_finds_the_tier_already_ended(self, monkeypatch):
        ends = in_days(30)
        _, _, processed = await stars_event(
            monkeypatch, Accounts.with_tier(), E.SUBSCRIPTION_REFUNDED, BillingEventProcessor(),
            recorded=RecordedPurchase("basic", ends), subscription_expires_at=ends, transaction_id="h1",
        )
        assert any("already ended" in warning for warning in processed.metadata.warnings)
