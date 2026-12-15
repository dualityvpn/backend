"""
Behavioral tests for Adapty v2 subscription/trial/access event processors.

Goal: lock in the rule that any active subscription (paid, trial, manual time-limited
grant, lifetime) grants unlimited traffic, while expired subscriptions and inactive
access levels reset to the default package.
"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


from adapters.adapty.event import AdaptyEventType
from tests.adapty_v2.adapty_fakes import DASHBOARD_PREMIUM, UTC, build_store_request, stub_package_handler
from tests.fakes.accounts import Accounts
from model.account.account import ProfileTier
from usecases.api.subscription.adapty_v2.events.access_events import (
    AccessEventProcessor,
)
from usecases.api.subscription.adapty_v2.events.subscription_events import (
    SubscriptionEventProcessor,
)
from usecases.api.subscription.adapty_v2.events.trial_events import (
    TrialEventProcessor,
)


@pytest.fixture
def stub_handlers(monkeypatch):
    """Patch PackageHandler/UserHandler/TierHandler usage so tests run without infra."""
    package_handler = stub_package_handler()

    user_handler = MagicMock()
    tier_handler = MagicMock()

    async def _set_tier(user, tier, active_until=None, access_level_id=None):
        tier_before = user.tier.tier
        user.tier.tier = tier
        user.tier.active_until = active_until
        user.tier.access_level_id = access_level_id
        return tier_before, tier

    async def _downgrade(user, tier=ProfileTier.FREE, revoke_lifetime=False):
        tier_before = user.tier.tier
        user.tier.tier = tier
        user.tier.active_until = None
        return tier_before, tier

    tier_handler.set_user_tier = AsyncMock(side_effect=_set_tier)
    tier_handler.downgrade_user = AsyncMock(side_effect=_downgrade)
    user_handler.update_user = AsyncMock(return_value=None)
    user_handler.persist_tier_fields = AsyncMock(return_value=None)

    return {
        "package": package_handler,
        "user": user_handler,
        "tier": tier_handler,
    }


def _install_handlers(processor, handlers, user):
    processor.user_handler = handlers["user"]
    processor.tier_handler = handlers["tier"]
    handlers["user"].get_user = AsyncMock(return_value=user)


class TestSubscriptionEvents:
    @pytest.mark.asyncio
    async def test_subscription_started_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier()
        processor = SubscriptionEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        expires_at = datetime.now(UTC) + timedelta(days=30)
        request = build_store_request(AdaptyEventType.SUBSCRIPTION_STARTED, expires_at=expires_at)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            result = await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()
        assert user.tier.tier == ProfileTier.SUBSCRIPTION
        assert user.tier.active_until == expires_at
        assert "unlimited traffic" in result.action_taken

    @pytest.mark.asyncio
    async def test_subscription_renewed_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = SubscriptionEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        expires_at = datetime.now(UTC) + timedelta(days=30)
        request = build_store_request(AdaptyEventType.SUBSCRIPTION_RENEWED, expires_at=expires_at)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()

    @pytest.mark.asyncio
    async def test_subscription_expired_resets_to_default(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = SubscriptionEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(AdaptyEventType.SUBSCRIPTION_EXPIRED)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].reset_to_default.assert_awaited_once()
        stub_handlers["package"].set_unlimited.assert_not_called()
        assert user.tier.tier == ProfileTier.FREE

    @pytest.mark.asyncio
    async def test_subscription_started_already_expired_downgrades(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = SubscriptionEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(
            AdaptyEventType.SUBSCRIPTION_STARTED,
            expires_at=datetime.now(UTC) - timedelta(seconds=10),
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].reset_to_default.assert_awaited_once()
        stub_handlers["package"].set_unlimited.assert_not_called()


class TestTrialEvents:
    @pytest.mark.asyncio
    async def test_trial_started_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier()
        processor = TrialEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(
            AdaptyEventType.TRIAL_STARTED,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()

    @pytest.mark.asyncio
    async def test_trial_converted_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = TrialEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(
            AdaptyEventType.TRIAL_CONVERTED,
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()

    @pytest.mark.asyncio
    async def test_trial_expired_resets_to_default(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = TrialEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(AdaptyEventType.TRIAL_EXPIRED)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].reset_to_default.assert_awaited_once()
        stub_handlers["package"].set_unlimited.assert_not_called()
        assert user.tier.tier == ProfileTier.FREE


class TestAccessEvents:
    @pytest.mark.asyncio
    async def test_access_lifetime_grant_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier()
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty",
            base_plan_id=None,
            access_level_id="premium",
            is_lifetime=True,
            is_active=True,
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()
        assert user.tier.tier == ProfileTier.LIFETIME

    @pytest.mark.asyncio
    async def test_access_time_limited_grant_sets_unlimited(self, stub_handlers):
        user = Accounts.with_tier()
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        expires_at = datetime.now(UTC) + timedelta(days=30)
        request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty",
            base_plan_id=None,
            access_level_id="premium",
            is_lifetime=False,
            is_active=True,
            expires_at=expires_at,
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        stub_handlers["package"].add_package.assert_not_called()
        assert user.tier.tier == ProfileTier.SUBSCRIPTION
        assert user.tier.active_until == expires_at

    @pytest.mark.asyncio
    async def test_access_inactive_resets_to_default(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty",
            base_plan_id=None,
            access_level_id="premium",
            is_lifetime=False,
            is_active=False,
        )

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(request)

        stub_handlers["package"].reset_to_default.assert_awaited_once()
        stub_handlers["package"].set_unlimited.assert_not_called()
        assert user.tier.tier == ProfileTier.FREE

    @staticmethod
    def _store_access_level(expires_at):
        """A Play basic access level as Adapty sends it after a purchase: both expiry fields set."""
        request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            access_level_id="basic",
            is_active=True,
            expires_at=expires_at,
        )
        request.event.event_properties.expires_at = expires_at
        return request

    @pytest.mark.asyncio
    async def test_active_store_access_without_a_subscription_grants_it(self, stub_handlers):
        """A website purchase whose subscription_started never came: the access level grants the tier."""
        user = Accounts.with_tier()
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)
        expires_at = datetime.now(UTC) + timedelta(days=30)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(self._store_access_level(expires_at))

        stub_handlers["package"].set_unlimited.assert_awaited_once()
        assert user.tier.tier == ProfileTier.SUBSCRIPTION
        assert user.tier.active_until == expires_at
        assert user.tier.access_level_id == "basic"

    @pytest.mark.asyncio
    async def test_store_access_with_a_subscription_only_records_the_level(self, stub_handlers):
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION)
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(self._store_access_level(datetime.now(UTC) + timedelta(days=30)))

        stub_handlers["tier"].set_user_tier.assert_not_called()
        stub_handlers["package"].set_unlimited.assert_not_called()
        assert user.tier.access_level_id == "basic"

    @pytest.mark.asyncio
    async def test_store_access_that_has_ended_grants_nothing(self, stub_handlers):
        user = Accounts.with_tier()
        processor = AccessEventProcessor()
        _install_handlers(processor, stub_handlers, user)

        with patch.object(processor, "_get_package_handler", return_value=stub_handlers["package"]):
            await processor.process(self._store_access_level(datetime.now(UTC) - timedelta(minutes=1)))

        stub_handlers["tier"].set_user_tier.assert_not_called()
        assert user.tier.tier == ProfileTier.FREE
