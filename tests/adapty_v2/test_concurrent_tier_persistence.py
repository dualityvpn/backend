"""
Regression tests for the lost-update race between two near-simultaneous Adapty
webhooks for the same user (e.g. `subscription_started` and `access_level_updated`).

Root cause: every tier write persisted the whole UserAccount via replace_one from
an in-memory snapshot taken at handler start. When `access_level_updated` (which only
intends to change `tier.access_level_id`) writes its stale snapshot after
`subscription_started` upgraded the tier, it clobbers `tier.tier` back to FREE.

These tests exercise the PERSISTENCE layer (replace_one vs targeted $set), which the
existing processor tests stub out entirely.
"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest


from adapters.adapty.event import AdaptyEventType
from tests.adapty_v2.adapty_fakes import UTC, build_store_request, stub_package_handler
from tests.fakes.accounts import Accounts, FakeUserStore
from model.account.account import ProfileTier
from usecases.api.subscription.adapty_v2.events.access_events import (
    AccessEventProcessor,
)
from usecases.api.subscription.adapty_v2.events.subscription_events import (
    SubscriptionEventProcessor,
)
from usecases.api.subscription.adapty_v2.handlers import user_handler as user_handler_module
from usecases.api.subscription.adapty_v2.handlers.user_handler import UserHandler


class TestConcurrentTierPersistence:
    @pytest.mark.asyncio
    async def test_access_level_update_does_not_clobber_concurrent_subscription(self, monkeypatch):
        """access_level_updated must not revert a tier that subscription_started just set.

        Reproduces the production race: the access handler read the user (FREE) before
        the subscription handler committed SUBSCRIPTION, then wrote afterwards.
        """
        user_id = uuid4()
        user = Accounts.with_tier(uuid=user_id, tier=ProfileTier.FREE)
        store = FakeUserStore(user)
        monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: store)

        # The access handler's stale snapshot, captured BEFORE the subscription write.
        stale_user = await store.get_single()
        assert stale_user.tier.tier == ProfileTier.FREE

        # subscription_started processes fully and commits SUBSCRIPTION.
        sub = SubscriptionEventProcessor()
        expires_at = datetime.now(UTC) + timedelta(days=30)
        sub_request = build_store_request(
            AdaptyEventType.SUBSCRIPTION_STARTED,
            user_id=str(user_id),
            expires_at=expires_at,
        )
        with patch.object(sub, "_get_package_handler", return_value=stub_package_handler()):
            await sub.process(sub_request)

        committed = await store.get_single()
        assert committed.tier.tier == ProfileTier.SUBSCRIPTION  # sanity: subscription committed

        # access_level_updated processes using its STALE snapshot and writes last.
        acc = AccessEventProcessor()
        acc._get_user = AsyncMock(return_value=stale_user)
        access_request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            user_id=str(user_id),
            is_active=True,
        )
        with patch.object(acc, "_get_package_handler", return_value=stub_package_handler()):
            await acc.process(access_request)

        final = await store.get_single()
        assert final.tier.tier == ProfileTier.SUBSCRIPTION, (
            "access_level_updated clobbered the tier set by subscription_started"
        )
        assert final.tier.access_level_id == "basic"

    @pytest.mark.asyncio
    async def test_persist_tier_fields_matches_full_document_serialization(self, monkeypatch):
        """$set values must equal the full-document serialized form (BSON-safe types)."""
        user = Accounts.with_tier()
        user.tier.tier = ProfileTier.SUBSCRIPTION
        user.tier.active_until = datetime(2026, 7, 5, 18, 24, 42, tzinfo=UTC)
        user.tier.access_level_id = "basic"

        captured = {}

        class CaptureStore:
            async def update(self, item, spec, upsert=True, custom_update_set=None):
                captured["set"] = custom_update_set

        monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: CaptureStore())

        await UserHandler.persist_tier_fields(user, "tier", "active_until")

        set_ops = captured["set"]["$set"]
        expected_tier_doc = user.serialize()["tier"]

        assert set_ops["tier.tier"] == expected_tier_doc["tier"]
        assert set_ops["tier.active_until"] == expected_tier_doc["active_until"]
        # enum must be serialized to its int value, datetime to a string — never raw
        # Python objects that motor/BSON cannot encode.
        assert isinstance(set_ops["tier.tier"], int)
        assert isinstance(set_ops["tier.active_until"], str)
        # only requested fields are written
        assert "tier.access_level_id" not in set_ops

    @pytest.mark.asyncio
    async def test_access_simple_update_only_persists_access_level_id(self, monkeypatch):
        """The simple access-level path must write only tier.access_level_id via $set."""
        user_id = uuid4()
        user = Accounts.with_tier(uuid=user_id, tier=ProfileTier.SUBSCRIPTION)
        user.tier.access_level_id = None

        captured = {}

        class CaptureStore:
            async def get_single(self, spec=None, sort=None):
                return user

            async def update(self, item, spec, upsert=True, custom_update_set=None):
                captured["set"] = custom_update_set

        monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: CaptureStore())

        acc = AccessEventProcessor()
        acc._get_user = AsyncMock(return_value=user)
        request = build_store_request(
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            user_id=str(user_id),
            is_active=True,
        )
        with patch.object(acc, "_get_package_handler", return_value=stub_package_handler()):
            await acc.process(request)

        assert captured["set"] is not None, "access update must use a targeted $set, not replace_one"
        assert set(captured["set"]["$set"].keys()) == {"tier.access_level_id"}
        assert captured["set"]["$set"]["tier.access_level_id"] == "basic"
