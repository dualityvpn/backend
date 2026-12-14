"""
Regression tests for access levels granted through Adapty's SERVER-SIDE API.

Such a grant arrives as `access_level_updated` with store `adapty` and vendor product
id `adapty_server_side_product` for EVERY access level. The id was missing from the
product catalog, so the event fell into the generic access-level path, which stored
`tier.access_level_id` but left the tier FREE.

A server-side grant must behave exactly like the equivalent dashboard grant
(the catalogue's `adapty` product ids), with the access level
taken from the event. These tests run the real TierHandler/UserHandler against a fake
store, so the persisted tier document is what gets compared.
"""
import logging
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest


from adapters.adapty.event import AdaptyEventType
from tests.adapty_v2.adapty_fakes import (
    AccessLevel,
    DASHBOARD_BASIC,
    DASHBOARD_PREMIUM,
    SERVER_SIDE,
    UTC,
    build_request,
    stripe_product,
    stub_package_handler,
)
from tests.fakes.accounts import Accounts, FakeUserStore
from tests.fakes.catalog import PAYMENT_METHOD_STORE, PREMIUM_MONTH, PREMIUM_YEAR
from model.account.account import ProfileTier, UserAccount
from duality_config.catalog import InstalledConfig, Store
from model.payment.adapty_pseudo_product import AdaptyPseudoProduct
from model.traffic.package import PackageID
from usecases.api.subscription.adapty_v2.events.access_events import (
    AccessEventProcessor,
)
from usecases.api.subscription.adapty_v2.events.subscription_events import (
    SubscriptionEventProcessor,
)
from usecases.api.subscription.adapty_v2.handlers import user_handler as user_handler_module

# What a manual grant event carries unless the test says otherwise.
MANUAL_GRANT = dict(store=Store.ADAPTY.value, access_level_id=AccessLevel.PREMIUM, is_lifetime=False, is_active=True)
STRIPE_PREMIUM_MONTH = tuple(stripe_product(PREMIUM_MONTH).values())


async def _process(monkeypatch, user: UserAccount, processor=None, **request_kwargs) -> dict:
    """Run one event through a real processor and return everything observable."""
    store = FakeUserStore(user)
    monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: store)
    package_handler = stub_package_handler()
    processor = processor or AccessEventProcessor()
    event_type = request_kwargs.pop("event_type", AdaptyEventType.ACCESS_LEVEL_UPDATED)
    request = build_request(event_type, user.uuid, **{**MANUAL_GRANT, **request_kwargs})

    with patch.object(processor, "_get_package_handler", return_value=package_handler):
        processed = await processor.process(request)

    stored = await store.get_single()
    return {
        "tier": stored.tier.tier,
        "active_until": stored.tier.active_until,
        "access_level_id": stored.tier.access_level_id,
        "is_premium": stored.tier.is_premium,
        "is_lifetime": stored.tier.is_life_time,
        "tier_before": processed.tier_before,
        "tier_after": processed.tier_after,
        "package_added": processed.package_added,
        "package_as_new": processed.package_as_new,
        "action_taken": processed.action_taken,
        "warnings": list(processed.metadata.warnings),
        "set_unlimited": package_handler.set_unlimited.await_count,
        "reset_to_default": package_handler.reset_to_default.await_count,
        "add_package": package_handler.add_package.await_count,
    }


class TestServerSideCatalog:
    def test_server_side_id_is_the_one_adapty_sends(self):
        assert AdaptyPseudoProduct.SERVER_SIDE == "adapty_server_side_product"

    def test_access_level_maps_to_equivalent_dashboard_product(self):
        premium = InstalledConfig.catalog().get_manual_grant_by_access_level("premium")
        basic = InstalledConfig.catalog().get_manual_grant_by_access_level("basic")

        assert [premium.adapty_product_id, basic.adapty_product_id] == [DASHBOARD_PREMIUM, DASHBOARD_BASIC]
        assert premium is InstalledConfig.catalog().resolve_product(DASHBOARD_PREMIUM, "adapty")
        assert basic is InstalledConfig.catalog().resolve_product(DASHBOARD_BASIC, "adapty")
        assert premium.access_level == AccessLevel.PREMIUM
        assert basic.access_level == AccessLevel.BASIC

    @pytest.mark.parametrize("access_level_id", ["vip", "", None, "Premium"])
    def test_unknown_access_level_has_no_manual_grant(self, access_level_id):
        assert InstalledConfig.catalog().get_manual_grant_by_access_level(access_level_id) is None

    def test_server_side_id_stays_out_of_generic_resolution(self):
        """The id alone does not identify a product, for any store."""
        for store in ("adapty", "stripe", "app_store", "play_store", PAYMENT_METHOD_STORE):
            assert InstalledConfig.catalog().resolve_product(SERVER_SIDE, store) is None


class TestServerSideGrant:
    @pytest.mark.asyncio
    async def test_lifetime_premium_grant(self, monkeypatch):
        """The production case: premium, no expires_at -> lifetime premium."""
        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            vendor_product_id=SERVER_SIDE,
            access_level_id="premium",
            is_lifetime=True,
        )

        assert result["tier"] == ProfileTier.LIFETIME
        assert result["active_until"] is None
        assert result["access_level_id"] == "premium"
        assert result["is_premium"] is True
        assert result["is_lifetime"] is True
        assert result["set_unlimited"] == 1
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_lifetime_premium_grant_matches_dashboard(self, monkeypatch):
        server_side = await _process(
            monkeypatch, Accounts.with_tier(), vendor_product_id=SERVER_SIDE, is_lifetime=True
        )
        dashboard = await _process(
            monkeypatch, Accounts.with_tier(), vendor_product_id=DASHBOARD_PREMIUM, is_lifetime=True
        )

        assert server_side == dashboard

    @pytest.mark.asyncio
    @pytest.mark.parametrize("is_lifetime", [False, None])
    async def test_active_grant_without_flag_or_expiry_is_ignored(self, monkeypatch, is_lifetime):
        """Adapty marks a no-expiry grant is_lifetime; anything else is not guessed at."""
        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            vendor_product_id=SERVER_SIDE,
            access_level_id="premium",
            is_lifetime=is_lifetime,
        )

        assert result["tier"] == ProfileTier.FREE
        assert result["access_level_id"] is None
        assert result["set_unlimited"] == 0
        assert len(result["warnings"]) == 1

    @pytest.mark.asyncio
    async def test_heals_account_stuck_with_access_level_but_free_tier(self, monkeypatch):
        """State left behind by the bug: access_level_id stored, tier FREE."""
        user = Accounts.with_tier(tier=ProfileTier.FREE, access_level_id="premium")

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium", is_lifetime=True
        )

        assert result["tier"] == ProfileTier.LIFETIME
        assert result["is_premium"] is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize("expiry_field", ["expires_at", "subscription_expires_at"])
    async def test_timed_premium_grant_matches_dashboard(self, monkeypatch, expiry_field):
        expires_at = datetime.now(UTC) + timedelta(days=30)
        kwargs = {expiry_field: expires_at, "access_level_id": "premium", "is_lifetime": False}

        server_side = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=SERVER_SIDE, **kwargs)
        dashboard = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=DASHBOARD_PREMIUM, **kwargs)

        assert server_side["tier"] == ProfileTier.SUBSCRIPTION
        assert server_side["active_until"] == expires_at
        assert server_side["access_level_id"] == "premium"
        assert server_side["is_premium"] is True
        assert server_side["is_lifetime"] is False
        assert server_side["package_added"] == PackageID.RECURRENT_MEDIUM
        assert server_side["set_unlimited"] == 1
        assert server_side == dashboard

    @pytest.mark.asyncio
    async def test_basic_lifetime_grant_matches_dashboard(self, monkeypatch):
        kwargs = dict(access_level_id="basic", is_lifetime=True)

        server_side = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=SERVER_SIDE, **kwargs)
        dashboard = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=DASHBOARD_BASIC, **kwargs)

        assert server_side["tier"] == ProfileTier.LIFETIME
        assert server_side["access_level_id"] == "basic"
        assert server_side == dashboard

    @pytest.mark.asyncio
    async def test_basic_timed_grant_matches_dashboard(self, monkeypatch):
        expires_at = datetime.now(UTC) + timedelta(days=7)
        kwargs = dict(access_level_id="basic", is_lifetime=False, expires_at=expires_at)

        server_side = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=SERVER_SIDE, **kwargs)
        dashboard = await _process(monkeypatch, Accounts.with_tier(), vendor_product_id=DASHBOARD_BASIC, **kwargs)

        assert server_side["tier"] == ProfileTier.SUBSCRIPTION
        assert server_side["active_until"] == expires_at
        assert server_side["access_level_id"] == "basic"
        # Basic, not the premium package the single vendor id might suggest.
        assert server_side["package_added"] == PackageID.RECCURENT_BASIC
        assert server_side == dashboard


class TestServerSideUnknownAccessLevel:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("access_level_id", ["vip", None])
    @pytest.mark.parametrize("is_active", [True, False])
    async def test_unknown_access_level_is_ignored_and_logged(
        self, monkeypatch, caplog, access_level_id, is_active
    ):
        expires_at = datetime.now(UTC) + timedelta(days=30)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=expires_at, access_level_id="basic")

        with caplog.at_level(logging.WARNING):
            result = await _process(
                monkeypatch,
                user,
                vendor_product_id=SERVER_SIDE,
                access_level_id=access_level_id,
                is_active=is_active,
                is_lifetime=True,
            )

        # Nothing about the user changed.
        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["active_until"] == expires_at
        assert result["access_level_id"] == "basic"
        assert result["tier_before"] == result["tier_after"] == ProfileTier.SUBSCRIPTION
        assert result["set_unlimited"] == 0
        assert result["reset_to_default"] == 0
        assert result["add_package"] == 0
        # ...and it is visible in the logs and in the processed event.
        assert len(result["warnings"]) == 1
        assert "Unknown access level" in result["warnings"][0]
        assert any(
            record.levelno == logging.WARNING and "Unknown access level" in record.getMessage()
            for record in caplog.records
        )


class TestServerSideRevoke:
    @pytest.mark.asyncio
    async def test_revoke_of_lifetime_grant_matches_dashboard(self, monkeypatch):
        def granted_user():
            return Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")

        kwargs = dict(access_level_id="premium", is_active=False, is_lifetime=True)
        server_side = await _process(monkeypatch, granted_user(), vendor_product_id=SERVER_SIDE, **kwargs)
        dashboard = await _process(monkeypatch, granted_user(), vendor_product_id=DASHBOARD_PREMIUM, **kwargs)

        assert server_side["tier"] == ProfileTier.FREE
        assert server_side["active_until"] is None
        assert server_side["access_level_id"] is None
        assert server_side["is_premium"] is False
        assert server_side["is_lifetime"] is False
        assert server_side["reset_to_default"] == 1
        assert server_side["set_unlimited"] == 0
        assert server_side == dashboard

    @pytest.mark.asyncio
    async def test_expiry_of_timed_grant_matches_dashboard(self, monkeypatch):
        expired_at = datetime.now(UTC) - timedelta(minutes=1)

        def granted_user():
            return Accounts.with_tier(
                tier=ProfileTier.SUBSCRIPTION,
                active_until=datetime.now(UTC) + timedelta(seconds=30),
                access_level_id="premium",
            )

        kwargs = dict(access_level_id="premium", is_active=False, is_lifetime=False, expires_at=expired_at)
        server_side = await _process(monkeypatch, granted_user(), vendor_product_id=SERVER_SIDE, **kwargs)
        dashboard = await _process(monkeypatch, granted_user(), vendor_product_id=DASHBOARD_PREMIUM, **kwargs)

        assert server_side["tier"] == ProfileTier.FREE
        assert server_side["active_until"] is None
        assert server_side["access_level_id"] is None
        assert server_side["reset_to_default"] == 1
        assert server_side == dashboard

    @pytest.mark.asyncio
    async def test_inactive_event_without_expiry_downgrades_not_lifetime(self, monkeypatch):
        """The no-expiry => lifetime rule must never apply to an inactive access level."""
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="basic")

        result = await _process(
            monkeypatch,
            user,
            vendor_product_id=SERVER_SIDE,
            access_level_id="basic",
            is_active=False,
            is_lifetime=False,
        )

        assert result["tier"] == ProfileTier.FREE
        assert result["access_level_id"] is None
        assert result["reset_to_default"] == 1


class TestOtherPathsUnchanged:
    """The fix must not alter dashboard grants or regular store events."""

    @pytest.mark.asyncio
    async def test_dashboard_lifetime_premium_grant(self, monkeypatch):
        result = await _process(
            monkeypatch, Accounts.with_tier(), vendor_product_id=DASHBOARD_PREMIUM, is_lifetime=True
        )

        assert result["tier"] == ProfileTier.LIFETIME
        assert result["active_until"] is None
        assert result["access_level_id"] == "premium"
        assert result["set_unlimited"] == 1
        assert result["package_added"] is None

    @pytest.mark.asyncio
    async def test_dashboard_timed_basic_grant(self, monkeypatch):
        expires_at = datetime.now(UTC) + timedelta(days=30)

        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            vendor_product_id=DASHBOARD_BASIC,
            access_level_id="basic",
            subscription_expires_at=expires_at,
        )

        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["active_until"] == expires_at
        assert result["access_level_id"] == "basic"
        assert result["package_added"] == PackageID.RECCURENT_BASIC

    @pytest.mark.asyncio
    async def test_dashboard_revoke(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")

        result = await _process(
            monkeypatch, user, vendor_product_id=DASHBOARD_PREMIUM, is_active=False, is_lifetime=True
        )

        assert result["tier"] == ProfileTier.FREE
        assert result["access_level_id"] is None
        assert result["reset_to_default"] == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "store, vendor_product_id, base_plan_id",
        [
            STRIPE_PREMIUM_MONTH,
            ("app_store", PREMIUM_MONTH.stores.app_store, None),
        ],
    )
    async def test_store_access_level_update_only_stores_access_level(
        self, monkeypatch, store, vendor_product_id, base_plan_id
    ):
        """A real-store access_level_updated still leaves the tier to subscription events."""
        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            store=store,
            vendor_product_id=vendor_product_id,
            base_plan_id=base_plan_id,
            access_level_id="premium",
            subscription_expires_at=datetime.now(UTC) + timedelta(days=30),
        )

        assert result["tier"] == ProfileTier.FREE
        assert result["access_level_id"] == "premium"
        assert result["set_unlimited"] == 0
        assert result["reset_to_default"] == 0
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_server_side_id_from_another_store_is_not_a_grant(self, monkeypatch):
        """Only store `adapty` is trusted to mean a server-side grant."""
        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            store="stripe",
            vendor_product_id=SERVER_SIDE,
            access_level_id="premium",
            is_lifetime=True,
        )

        assert result["tier"] == ProfileTier.FREE
        assert result["access_level_id"] == "premium"
        assert result["set_unlimited"] == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "store, vendor_product_id, base_plan_id, package_id",
        [
            (*STRIPE_PREMIUM_MONTH, PackageID.RECURRENT_MEDIUM),
            ("app_store", PREMIUM_YEAR.stores.app_store, None, PackageID.RECURRENT_LARGE),
        ],
    )
    async def test_store_subscription_started(
        self, monkeypatch, store, vendor_product_id, base_plan_id, package_id
    ):
        expires_at = datetime.now(UTC) + timedelta(days=30)

        result = await _process(
            monkeypatch,
            Accounts.with_tier(),
            processor=SubscriptionEventProcessor(),
            event_type=AdaptyEventType.SUBSCRIPTION_STARTED,
            store=store,
            vendor_product_id=vendor_product_id,
            base_plan_id=base_plan_id,
            access_level_id="premium",
            subscription_expires_at=expires_at,
        )

        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["active_until"] == expires_at
        assert result["access_level_id"] == "premium"
        assert result["package_added"] == package_id
        assert result["set_unlimited"] == 1
        assert result["warnings"] == []


class TestServerSideNeverTakesAwayWhatTheUserHolds:
    """Server-side events were ignored before this fix; they must not downgrade a
    paying user or shorten what the user already has."""

    @pytest.mark.asyncio
    async def test_inactive_event_does_not_downgrade_a_paying_subscriber(self, monkeypatch):
        paid_until = datetime.now(UTC) + timedelta(days=20)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=paid_until, access_level_id="basic")

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium",
            is_active=False, is_lifetime=False, expires_at=datetime.now(UTC),
        )

        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["active_until"] == paid_until
        assert result["access_level_id"] == "basic"
        assert result["reset_to_default"] == 0
        assert len(result["warnings"]) == 1

    @pytest.mark.asyncio
    async def test_inactive_event_without_expiry_does_not_downgrade_a_paying_subscriber(self, monkeypatch):
        paid_until = datetime.now(UTC) + timedelta(days=20)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=paid_until, access_level_id="basic")

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium",
            is_active=False, is_lifetime=True,
        )

        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["reset_to_default"] == 0

    @pytest.mark.asyncio
    async def test_timed_grant_does_not_replace_lifetime(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium",
            is_lifetime=False, expires_at=datetime.now(UTC) + timedelta(days=30),
        )

        assert result["tier"] == ProfileTier.LIFETIME
        assert result["active_until"] is None
        assert len(result["warnings"]) == 1

    @pytest.mark.asyncio
    async def test_timed_grant_does_not_shorten_a_longer_subscription(self, monkeypatch):
        paid_until = datetime.now(UTC) + timedelta(days=300)
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=paid_until, access_level_id="premium")

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium",
            is_lifetime=False, expires_at=datetime.now(UTC) + timedelta(days=30),
        )

        assert result["active_until"] == paid_until
        assert len(result["warnings"]) == 1

    @pytest.mark.asyncio
    async def test_timed_grant_extends_a_shorter_subscription(self, monkeypatch):
        granted_until = datetime.now(UTC) + timedelta(days=30)
        user = Accounts.with_tier(
            tier=ProfileTier.SUBSCRIPTION,
            active_until=datetime.now(UTC) + timedelta(days=3),
            access_level_id="premium",
        )

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium",
            is_lifetime=False, expires_at=granted_until,
        )

        assert result["tier"] == ProfileTier.SUBSCRIPTION
        assert result["active_until"] == granted_until
        assert result["warnings"] == []

    @pytest.mark.asyncio
    async def test_lifetime_grant_upgrades_a_paying_subscriber(self, monkeypatch):
        user = Accounts.with_tier(
            tier=ProfileTier.SUBSCRIPTION,
            active_until=datetime.now(UTC) + timedelta(days=20),
            access_level_id="basic",
        )

        result = await _process(
            monkeypatch, user, vendor_product_id=SERVER_SIDE, access_level_id="premium", is_lifetime=True,
        )

        assert result["tier"] == ProfileTier.LIFETIME
        assert result["access_level_id"] == "premium"
