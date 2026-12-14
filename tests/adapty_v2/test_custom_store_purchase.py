"""
Purchases registered through Adapty's server-side setTransaction for a custom store
(Telegram Stars, a payment method): one-time purchases of a period product. Adapty
reports them as `access_level_updated` with the access level's expiry, which must
write a SUBSCRIPTION tier like any store subscription; a refund ends it. Runs the
real processors against a fake store, so the stored tier is what is compared.
"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest


from adapters.adapty.event import AdaptyEventType
from tests.adapty_v2.adapty_fakes import UTC, build_request, stub_package_handler
from tests.fakes.accounts import Accounts, FakeUserStore
from tests.fakes.catalog import BASIC_MONTH, Catalogue, PAYMENT_METHOD_STORE, PREMIUM_YEAR, STARS_PRODUCT
from model.account.account import ProfileTier, UserAccount
from model.traffic.package import PackageID
from model.voucher import VoucherStatus
from usecases.api.subscription.adapty_purchase import RecordedPurchase
from usecases.api.subscription.adapty_v2.events import external_stores
from usecases.api.subscription.adapty_v2.events.access_events import AccessEventProcessor
from usecases.api.subscription.adapty_v2.events.purchase_events import PurchaseEventProcessor
from usecases.api.subscription.adapty_v2.handlers import user_handler as user_handler_module

STORES = ["telegram_stars", PAYMENT_METHOD_STORE, "voucher"]


async def process(monkeypatch, user: UserAccount, store: str, event_type=AdaptyEventType.ACCESS_LEVEL_UPDATED,
                  processor=None, recorded=None, **props):
    """``recorded``: our record of the purchase (RecordedPurchase), None when there is none."""
    store_ = FakeUserStore(user)
    monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: store_)
    lookup = AsyncMock(return_value=recorded)
    monkeypatch.setattr(external_stores, "recorded_purchase", lookup)
    packages = stub_package_handler()
    processor = processor or AccessEventProcessor()
    defaults = {
        "store": store, "vendor_product_id": Catalogue.store_product_id(BASIC_MONTH, store),
        "is_lifetime": False, "is_active": True, "environment": "sandbox",
    }
    if event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED:
        defaults["access_level_id"] = "basic"
    request = build_request(event_type, user.uuid, **{**defaults, **props})
    with patch.object(processor, "_get_package_handler", return_value=packages):
        processed = await processor.process(request)
    return await store_.get_single(), packages, processed


def in_days(days: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


class TestAnActivePurchase:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_a_free_account_gets_a_subscription_until_the_access_level_expires(self, monkeypatch, store):
        expires = in_days(30)
        stored, packages, processed = await process(monkeypatch, Accounts.with_tier(), store, expires_at=expires)
        assert stored.tier.tier == ProfileTier.SUBSCRIPTION and stored.tier.active_until == expires
        assert stored.tier.access_level_id == "basic" and stored.tier.is_premium
        assert packages.set_unlimited.await_count == 1 and processed.package_added == PackageID.RECCURENT_BASIC

    @pytest.mark.asyncio
    async def test_a_premium_year_bought_with_a_payment_method(self, monkeypatch):
        expires = in_days(365)
        stored, _, _ = await process(
            monkeypatch, Accounts.with_tier(), PAYMENT_METHOD_STORE, vendor_product_id=PREMIUM_YEAR.stores.custom_store,
            access_level_id="premium", expires_at=expires,
        )
        assert (stored.tier.tier, stored.tier.access_level_id, stored.tier.active_until) == (
            ProfileTier.SUBSCRIPTION, "premium", expires,
        )

    @pytest.mark.asyncio
    async def test_a_longer_subscription_held_already_is_not_shortened(self, monkeypatch):
        longer = in_days(200)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=longer, access_level_id="premium")
        stored, packages, processed = await process(monkeypatch, user, "telegram_stars", expires_at=in_days(30))
        assert stored.tier.active_until == longer and stored.tier.access_level_id == "premium"
        assert packages.set_unlimited.await_count == 0 and processed.metadata.warnings

    @pytest.mark.asyncio
    async def test_an_active_level_without_an_expiry_changes_nothing(self, monkeypatch):
        stored, _, processed = await process(monkeypatch, Accounts.with_tier(), "telegram_stars")
        assert stored.tier.tier == ProfileTier.FREE and processed.metadata.warnings

    @pytest.mark.asyncio
    async def test_a_lifetime_account_is_not_touched(self, monkeypatch):
        stored, _, _ = await process(monkeypatch, Accounts.with_tier(tier=ProfileTier.LIFETIME), "telegram_stars",
                                     expires_at=in_days(30))
        assert stored.tier.tier == ProfileTier.LIFETIME


class TestTheEndOfAPurchase:
    """An inactive level or a refund ends the tier only while the tier is this purchase's."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_the_tier_this_purchase_wrote_ends(self, monkeypatch, store):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        stored, packages, _ = await process(monkeypatch, user, store, is_active=False, expires_at=until)
        assert stored.tier.tier == ProfileTier.FREE and stored.tier.access_level_id is None
        assert packages.reset_to_default.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_stars_ending_does_not_end_an_app_store_year_bought_since(self, monkeypatch, store):
        """Stars basic for 30 days, then App Store premium yearly: on day 30 the Stars level expires."""
        app_store_until = in_days(335)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, processed = await process(monkeypatch, user, store, is_active=False, expires_at=in_days(0))
        assert (stored.tier.tier, stored.tier.active_until, stored.tier.access_level_id) == (
            ProfileTier.SUBSCRIPTION, app_store_until, "premium",
        )
        assert packages.reset_to_default.await_count == 0 and processed.metadata.warnings

    @pytest.mark.asyncio
    async def test_another_level_with_the_same_end_is_not_this_purchase(self, monkeypatch):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="premium")
        stored, _, _ = await process(monkeypatch, user, "telegram_stars", is_active=False, expires_at=until)
        assert stored.tier.tier == ProfileTier.SUBSCRIPTION

    @pytest.mark.asyncio
    async def test_a_free_account_stays_free(self, monkeypatch):
        stored, packages, _ = await process(monkeypatch, Accounts.with_tier(), "telegram_stars", is_active=False,
                                            expires_at=in_days(0))
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 0


class TestTheRefundEvent:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_a_refund_ends_the_tier_this_purchase_wrote(self, monkeypatch, store):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        stored, packages, _ = await process(
            monkeypatch, user, store, event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED,
            processor=PurchaseEventProcessor(), is_active=False, expires_at=until,
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_a_refund_does_not_end_an_app_store_year_bought_since(self, monkeypatch, store):
        app_store_until = in_days(335)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        stored, packages, processed = await process(
            monkeypatch, user, store, event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED,
            processor=PurchaseEventProcessor(), is_active=False,
        )
        assert stored.tier.tier == ProfileTier.SUBSCRIPTION and stored.tier.active_until == app_store_until
        assert packages.reset_to_default.await_count == 0 and processed.metadata.warnings

    @pytest.mark.asyncio
    async def test_an_app_store_refund_is_unchanged(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=in_days(300), access_level_id="premium")
        stored, packages, _ = await process(
            monkeypatch, user, "app_store", event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED,
            processor=PurchaseEventProcessor(), vendor_product_id=PREMIUM_YEAR.stores.app_store, is_active=False,
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1


class TestARefundIsMatchedByItsTransaction:
    """Our record of the purchase decides, whatever dates the refund event carries."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_an_inactive_event_dated_at_the_refund_ends_the_tier_this_purchase_wrote(self, monkeypatch, store):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        stored, packages, _ = await process(
            monkeypatch, user, store, is_active=False, expires_at=in_days(0),
            recorded=RecordedPurchase("basic", until),
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_a_refund_event_without_any_expiry_ends_the_tier_this_purchase_wrote(self, monkeypatch, store):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        stored, packages, _ = await process(
            monkeypatch, user, store, event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED,
            processor=PurchaseEventProcessor(), is_active=False, access_level_id=None,
            recorded=RecordedPurchase("basic", until),
        )
        assert stored.tier.tier == ProfileTier.FREE and packages.reset_to_default.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_another_stores_subscription_is_untouched_by_the_refund(self, monkeypatch, store):
        app_store_until = in_days(335)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=app_store_until, access_level_id="premium")
        for event_type, processor in ((AdaptyEventType.ACCESS_LEVEL_UPDATED, None),
                                      (AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED, PurchaseEventProcessor())):
            stored, packages, _ = await process(
                monkeypatch, user, store, event_type=event_type, processor=processor, is_active=False,
                expires_at=app_store_until, recorded=RecordedPurchase("basic", in_days(25)),
            )
            assert stored.tier.tier == ProfileTier.SUBSCRIPTION and stored.tier.active_until == app_store_until
            assert packages.reset_to_default.await_count == 0

    @pytest.mark.asyncio
    async def test_the_lookup_uses_the_events_transaction_id(self, monkeypatch):
        until = in_days(25)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=until, access_level_id="basic")
        await process(monkeypatch, user, "telegram_stars", is_active=False, transaction_id="tg-42",
                      recorded=RecordedPurchase("basic", until))
        external_stores.recorded_purchase.assert_awaited_once_with("telegram_stars", "tg-42")


class TestOurRecordOfAPurchase:

    @pytest.mark.asyncio
    async def test_a_stars_charge_is_found_by_its_adapty_transaction_id(self, monkeypatch):
        from model.payments.telegram_stars import StarsPaymentStatus, TelegramStarsPayment
        from usecases.api.subscription import adapty_purchase
        from usecases.api.subscription.telegram_stars import payments
        until = in_days(30)
        charge = TelegramStarsPayment(
            telegram_payment_charge_id="c" * 80, telegram_id=1, product_id=STARS_PRODUCT.id,
            amount_stars=Catalogue.stars_price(STARS_PRODUCT),
            status=StarsPaymentStatus.APPLIED, adapty_transaction_id="hx", access_until=until,
        )
        finder = AsyncMock(return_value=charge)
        monkeypatch.setattr(payments, "find_by_adapty_transaction", finder)
        recorded = await adapty_purchase.recorded_purchase("telegram_stars", "hx")
        finder.assert_awaited_once_with("hx")
        assert recorded == RecordedPurchase(STARS_PRODUCT.access_level, until)

    @pytest.mark.asyncio
    async def test_a_payment_with_a_payment_method_is_found_by_its_adapty_transaction(self, monkeypatch):
        from model.payments.external import ExternalPayment
        from usecases.api.subscription import adapty_purchase
        from usecases.api.subscription.payment_methods import payments
        until = in_days(365)
        payment = ExternalPayment(method_id=Catalogue.payment_method().id, external_id="pay-1", user_id=uuid4(),
                                  product_id=PREMIUM_YEAR.id, amount=1.0, currency="EUR",
                                  adapty_transaction_id="pay-1", access_until=until)
        finder = AsyncMock(return_value=payment)
        monkeypatch.setattr(payments, "find_by_adapty_transaction", finder)
        recorded = await adapty_purchase.recorded_purchase(PAYMENT_METHOD_STORE, "pay-1")
        finder.assert_awaited_once_with("pay-1")
        assert recorded == RecordedPurchase(PREMIUM_YEAR.access_level, until)

    @pytest.mark.asyncio
    async def test_a_redeemed_voucher_is_found_by_its_uuid(self):
        from model.voucher import VoucherKey
        from tests.voucher.vouchers import a_voucher, voucher_database
        from usecases.api.subscription import adapty_purchase
        from usecases.api.voucher.grant import voucher_transaction_id
        until = in_days(365)
        voucher = a_voucher(PREMIUM_YEAR.id, VoucherStatus.REDEEMED, redeemed_at=in_days(0), access_until=until)
        with voucher_database() as database:
            await database[VoucherKey.identity()].insert_one(voucher.serialize())

            recorded = await adapty_purchase.recorded_purchase("voucher", voucher_transaction_id(voucher))

        assert recorded == RecordedPurchase(PREMIUM_YEAR.access_level, until)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [VoucherStatus.ACTIVE, VoucherStatus.REVOKED])
    async def test_a_voucher_that_is_not_redeemed_or_an_id_that_is_not_one_has_no_record(self, status):
        from model.voucher import VoucherKey
        from tests.voucher.vouchers import a_voucher, voucher_database
        from usecases.api.subscription import adapty_purchase
        from usecases.api.voucher.grant import voucher_transaction_id
        voucher = a_voucher(PREMIUM_YEAR.id, status)
        with voucher_database() as database:
            await database[VoucherKey.identity()].insert_one(voucher.serialize())

            assert await adapty_purchase.recorded_purchase("voucher", voucher_transaction_id(voucher)) is None
            assert await adapty_purchase.recorded_purchase("voucher", "not-a-uuid") is None

    @pytest.mark.asyncio
    async def test_other_stores_and_missing_ids_have_no_record(self):
        from usecases.api.subscription import adapty_purchase
        assert await adapty_purchase.recorded_purchase("app_store", "x") is None
        assert await adapty_purchase.recorded_purchase("telegram_stars", None) is None


class TestTheOneTimePurchaseEvent:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("store", STORES)
    async def test_it_does_not_turn_a_subscription_product_into_a_data_pack(self, monkeypatch, store):
        stored, packages, processed = await process(
            monkeypatch, Accounts.with_tier(), store, event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            processor=PurchaseEventProcessor(),
        )
        assert stored.tier.tier == ProfileTier.FREE
        assert packages.add_package.await_count == 0 and "access level event" in processed.action_taken
