"""Adapty webhook sequences replayed on one account through ProcessAdaptyEventV2UseCase."""

import pytest

from model.account.account import ProfileTier
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.traffic.catalogue import package_factory
from tests.fakes.catalog import (
    BASIC_MONTH, BASIC_YEAR, LARGE_PACKAGE, MEDIUM_PACKAGE, PAYMENT_METHOD_STORE, PREMIUM_YEAR, SMALL_PACKAGE, Catalogue,
)
from .conftest import in_days

# A subscription with a free trial, and the trial's length in days.
TRIAL = Catalogue.with_app_store_trial()
TRIAL_DAYS = Catalogue.trial(TRIAL).days

APP_STORES = ["app_store", "play_store", "stripe"]
ALL_STORES = APP_STORES + [PAYMENT_METHOD_STORE]
CUSTOM_STORES = [PAYMENT_METHOD_STORE, "telegram_stars", "voucher"]


@pytest.mark.asyncio
@pytest.mark.parametrize("store", APP_STORES)
class TestStoreSubscriber:

    async def test_a_new_subscriber_gets_unlimited_basic(self, webhook, store):
        until = await webhook.subscribe(store)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == "basic"
        assert webhook.active_until == until
        assert webhook.traffic.limit is None

    async def test_a_renewal_moves_the_end(self, webhook, store):
        until = await webhook.subscribe(store, BASIC_YEAR, until=in_days(365))
        await webhook.subscription("subscription_renewed", store, BASIC_YEAR, in_days(730), "tx-2")
        await webhook.access_level(store, BASIC_YEAR, "basic", True, in_days(730), "tx-2")

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == in_days(730)
        assert webhook.active_until > until

    async def test_an_expiry_downgrades_to_free(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("subscription_renewal_cancelled", store, BASIC_MONTH, until,
                                   cancellation_reason="voluntarily_cancelled")
        await webhook.subscription("subscription_expired", store, BASIC_MONTH, until,
                                   cancellation_reason="voluntarily_cancelled")
        await webhook.access_level(store, BASIC_MONTH, "basic", False, until, will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size

    async def test_a_refund_downgrades_to_free(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("subscription_refunded", store, BASIC_MONTH, until,
                                   cancellation_reason="refund")
        await webhook.access_level(store, BASIC_MONTH, "basic", False, until, will_renew=False,
                                   is_refund=True, cancellation_reason="refund")

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size

    async def test_an_upgrade_gives_premium_until_the_new_end(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("subscription_renewal_cancelled", store, BASIC_MONTH, until,
                                   cancellation_reason="upgraded")
        await webhook.subscription("subscription_started", store, PREMIUM_YEAR, in_days(365), "tx-2")
        await webhook.access_level(store, PREMIUM_YEAR, "premium", True, in_days(365), "tx-2")

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == "premium"
        assert webhook.active_until == in_days(365)

    async def test_a_billing_issue_and_grace_period_keep_the_subscription(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("billing_issue_detected", store, BASIC_MONTH, until)
        await webhook.subscription("entered_grace_period", store, BASIC_MONTH, until)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == until

    async def test_a_renewal_after_a_grace_period_moves_the_end(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("entered_grace_period", store, BASIC_MONTH, until)
        await webhook.subscription("subscription_renewed", store, BASIC_MONTH, in_days(60), "tx-2")

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == in_days(60)

    async def test_a_cancelled_then_reactivated_renewal_keeps_the_subscription(self, webhook, store):
        until = await webhook.subscribe(store)
        await webhook.subscription("subscription_renewal_cancelled", store, BASIC_MONTH, until,
                                   cancellation_reason="voluntarily_cancelled")
        await webhook.subscription("subscription_renewal_reactivated", store, BASIC_MONTH, until)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == until

    async def test_a_converted_trial_gives_its_access_level(self, webhook, store):
        await webhook.subscription("trial_started", store, TRIAL, in_days(TRIAL_DAYS), trial_duration=TRIAL_DAYS)
        await webhook.access_level(store, TRIAL, TRIAL.access_level, True, in_days(TRIAL_DAYS))
        await webhook.subscription("trial_converted", store, TRIAL, in_days(TRIAL_DAYS + 30), "tx-2")
        await webhook.access_level(store, TRIAL, TRIAL.access_level, True, in_days(TRIAL_DAYS + 30), "tx-2")

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == TRIAL.access_level
        assert webhook.active_until == in_days(TRIAL_DAYS + 30)

    async def test_an_expired_trial_downgrades_to_free(self, webhook, store):
        await webhook.subscription("trial_started", store, TRIAL, in_days(TRIAL_DAYS), trial_duration=TRIAL_DAYS)
        await webhook.access_level(store, TRIAL, TRIAL.access_level, True, in_days(TRIAL_DAYS))
        await webhook.subscription("trial_expired", store, TRIAL, in_days(TRIAL_DAYS), trial_duration=TRIAL_DAYS)
        await webhook.access_level(store, TRIAL, TRIAL.access_level, False, in_days(TRIAL_DAYS), will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None

    async def test_a_redelivered_webhook_is_a_duplicate(self, webhook, store):
        started = webhook.subscription_body("subscription_started", store, BASIC_MONTH, in_days(30))
        await webhook.post(started)
        again = await webhook.post(started)

        assert again.value.success is False
        assert len(webhook.records) == 1

    async def test_webhooks_sharing_a_profile_event_id_are_both_processed(self, webhook, store):
        until = in_days(30)
        await webhook.subscription("subscription_started", store, BASIC_MONTH, until, event_id="one")
        await webhook.access_level(store, BASIC_MONTH, "basic", True, until, event_id="one")

        assert webhook.responses[0].value.success is True
        assert webhook.responses[1].value.success is True
        assert len(webhook.records) == 2
        assert webhook.tier["access_level_id"] == "basic"


@pytest.mark.asyncio
@pytest.mark.parametrize("store", ALL_STORES)
class TestDataPack:

    async def test_a_data_pack_on_a_free_user(self, webhook, store):
        await webhook.purchase("non_subscription_purchase", store, MEDIUM_PACKAGE)

        assert webhook.tier["tier"] == ProfileTier.CONSUMABLE_ACTIVE.value
        assert webhook.traffic.package_id == package_code(PackageID.MEDIUM)
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size + package_factory(PackageID.MEDIUM).size

    async def test_a_second_data_pack_extends_the_first(self, webhook, store):
        await webhook.purchase("non_subscription_purchase", store, SMALL_PACKAGE, "tx-p1")
        await webhook.purchase("non_subscription_purchase", store, SMALL_PACKAGE, "tx-p2")

        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size + 2 * package_factory(PackageID.SMALL).size

    async def test_a_refunded_data_pack_resets_to_free(self, webhook, store):
        await webhook.purchase("non_subscription_purchase", store, SMALL_PACKAGE, "tx-p1")
        await webhook.purchase("non_subscription_purchase_refunded", store, SMALL_PACKAGE, "tx-p1")

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size


@pytest.mark.asyncio
@pytest.mark.parametrize("store", ALL_STORES)
class TestLifetimeUser:

    async def test_store_events_leave_lifetime_unlimited(self, webhook, store):
        await webhook.lifetime_grant()
        until = in_days(30)
        await webhook.subscription("subscription_started", store, BASIC_MONTH, until)
        await webhook.access_level(store, BASIC_MONTH, "basic", True, until)
        await webhook.purchase("non_subscription_purchase", store, LARGE_PACKAGE)
        await webhook.subscription("subscription_refunded", store, BASIC_MONTH, until,
                                   cancellation_reason="refund")
        await webhook.subscription("subscription_expired", store, BASIC_MONTH, until)
        await webhook.access_level(store, BASIC_MONTH, "basic", False, until, will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.LIFETIME.value
        assert webhook.tier["access_level_id"] == "premium"
        assert webhook.active_until is None
        assert webhook.traffic.limit is None


@pytest.mark.asyncio
class TestPaymentMethodPurchase:

    async def test_access_level_then_purchase_gives_basic_until_expiry(self, webhook):
        until = in_days(30)
        webhook.record_purchase("invoice-1", "basic", until)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, until, "invoice-1",
                                   event_id="paid", will_renew=False)
        await webhook.purchase("non_subscription_purchase", PAYMENT_METHOD_STORE, BASIC_MONTH,
                               "invoice-1", event_id="paid")

        assert webhook.responses[0].value.success is True
        assert webhook.responses[1].value.success is True
        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == "basic"
        assert webhook.active_until == until
        assert webhook.traffic.limit is None

    async def test_purchase_then_access_level_gives_basic_until_expiry(self, webhook):
        until = in_days(30)
        webhook.record_purchase("invoice-1", "basic", until)
        await webhook.purchase("non_subscription_purchase", PAYMENT_METHOD_STORE, BASIC_MONTH,
                               "invoice-1", event_id="paid")
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, until, "invoice-1",
                                   event_id="paid", will_renew=False)

        assert webhook.responses[0].value.success is True
        assert webhook.responses[1].value.success is True
        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == until

    async def test_an_inactive_access_level_of_a_data_pack_keeps_the_pack(self, webhook):
        await webhook.purchase("non_subscription_purchase", PAYMENT_METHOD_STORE, SMALL_PACKAGE, "invoice-1")
        await webhook.access_level(PAYMENT_METHOD_STORE, SMALL_PACKAGE, "premium", False, in_days(30), "invoice-1",
                                   will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.CONSUMABLE_ACTIVE.value
        assert webhook.traffic.package_id == package_code(PackageID.SMALL)
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size + package_factory(PackageID.SMALL).size

    async def test_the_purchase_event_alone_changes_nothing(self, webhook):
        await webhook.purchase("non_subscription_purchase", PAYMENT_METHOD_STORE, BASIC_MONTH)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size

    async def test_an_ended_access_level_downgrades_to_free(self, webhook):
        until = in_days(30)
        webhook.record_purchase("invoice-1", "basic", until)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, until, "invoice-1",
                                   will_renew=False)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", False, until, "invoice-1",
                                   will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size

    async def test_a_refund_downgrades_to_free(self, webhook):
        until = in_days(30)
        webhook.record_purchase("invoice-1", "basic", until)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, until, "invoice-1",
                                   will_renew=False)
        await webhook.purchase("non_subscription_purchase_refunded", PAYMENT_METHOD_STORE, BASIC_MONTH,
                               "invoice-1", event_id="refund", cancellation_reason="refund")
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", False, until, "invoice-1",
                                   event_id="refund", will_renew=False, is_refund=True,
                                   cancellation_reason="refund")

        assert webhook.responses[1].value.success is True
        assert webhook.responses[2].value.success is True
        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.traffic.limit == package_factory(PackageID.DEFAULT).size
        assert webhook.tier["access_level_id"] is None

    async def test_premium_over_an_app_store_basic_runs_to_its_own_end(self, webhook):
        await webhook.subscribe("app_store")
        webhook.record_purchase("invoice-1", "premium", in_days(365))
        await webhook.access_level(PAYMENT_METHOD_STORE, PREMIUM_YEAR, "premium", True, in_days(365),
                                   "invoice-1", will_renew=False)

        assert webhook.tier["access_level_id"] == "premium"
        assert webhook.active_until == in_days(365)

    async def test_an_older_purchase_ending_leaves_a_newer_one(self, webhook):
        webhook.record_purchase("invoice-1", "basic", in_days(1))
        webhook.record_purchase("invoice-2", "basic", in_days(31))
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, in_days(1),
                                   "invoice-1", will_renew=False)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", True, in_days(31),
                                   "invoice-2", will_renew=False)
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", False, in_days(1),
                                   "invoice-1", will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == in_days(31)

    async def test_an_ended_access_level_leaves_an_app_store_subscription(self, webhook):
        until = await webhook.subscribe("app_store", until=in_days(60))
        webhook.record_purchase("invoice-1", "basic", in_days(30))
        await webhook.access_level(PAYMENT_METHOD_STORE, BASIC_MONTH, "basic", False, in_days(30),
                                   "invoice-1", will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == until


@pytest.mark.asyncio
@pytest.mark.parametrize("store", CUSTOM_STORES)
class TestCustomStoreSubscription:

    async def test_a_start_writes_the_level_of_its_product(self, webhook, store):
        webhook.record_purchase("tx-1", "basic", in_days(30))
        await webhook.subscription("subscription_started", store, BASIC_MONTH, in_days(30))

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == "basic"
        assert webhook.active_until == in_days(30)

    async def test_a_renewal_moves_the_end(self, webhook, store):
        webhook.record_purchase("tx-1", "basic", in_days(30))
        webhook.record_purchase("tx-2", "basic", in_days(60))
        await webhook.subscribe(store)
        await webhook.subscription("subscription_renewed", store, BASIC_MONTH, in_days(60), "tx-2")

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.active_until == in_days(60)

    async def test_an_expiry_clears_the_level(self, webhook, store):
        webhook.record_purchase("tx-1", "basic", in_days(30))
        await webhook.subscribe(store)
        await webhook.subscription("subscription_expired", store, BASIC_MONTH, in_days(30))
        await webhook.access_level(store, BASIC_MONTH, "basic", False, in_days(30), will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None

    async def test_a_refund_clears_the_level(self, webhook, store):
        webhook.record_purchase("tx-1", "basic", in_days(30))
        await webhook.subscribe(store)
        await webhook.subscription("subscription_refunded", store, BASIC_MONTH, in_days(30),
                                   cancellation_reason="refund")
        await webhook.access_level(store, BASIC_MONTH, "basic", False, in_days(30), will_renew=False,
                                   is_refund=True, cancellation_reason="refund")

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None


@pytest.mark.asyncio
class TestPaymentMethodSubscriptionEvents:

    async def test_a_premium_start_replaces_basic(self, webhook):
        webhook.record_purchase("tx-1", "basic", in_days(30))
        webhook.record_purchase("tx-2", "premium", in_days(365))
        await webhook.subscribe(PAYMENT_METHOD_STORE)
        await webhook.subscription("subscription_started", PAYMENT_METHOD_STORE, PREMIUM_YEAR,
                                   in_days(365), "tx-2")

        assert webhook.tier["access_level_id"] == "premium"
        assert webhook.active_until == in_days(365)

    async def test_an_expired_trial_clears_the_level(self, webhook):
        webhook.record_purchase("tx-1", TRIAL.access_level, in_days(TRIAL_DAYS))
        await webhook.subscription("trial_started", PAYMENT_METHOD_STORE, TRIAL, in_days(TRIAL_DAYS),
                                   trial_duration=TRIAL_DAYS)
        await webhook.access_level(PAYMENT_METHOD_STORE, TRIAL, TRIAL.access_level, True, in_days(TRIAL_DAYS))
        await webhook.subscription("trial_expired", PAYMENT_METHOD_STORE, TRIAL, in_days(TRIAL_DAYS),
                                   trial_duration=TRIAL_DAYS)
        await webhook.access_level(PAYMENT_METHOD_STORE, TRIAL, TRIAL.access_level, False, in_days(TRIAL_DAYS),
                                   will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value
        assert webhook.tier["access_level_id"] is None
