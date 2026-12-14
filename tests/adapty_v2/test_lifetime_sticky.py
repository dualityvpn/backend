"""
LIFETIME is permanent against purchase and store events.

Production case: customers were given LIFETIME Premium by hand and most of them
also have a Stripe subscription that keeps renewing. Before the fix
`subscription_renewed` overwrote LIFETIME with SUBSCRIPTION and
`subscription_expired` / a refund turned LIFETIME into FREE.

The rule lives in `usecases/api/subscription/lifetime_policy.py`. These tests run
the real processors, TierHandler, UserHandler and PackageHandler against in-memory
stores (see `lifetime_matrix.py`) and compare the stored tier document and the
traffic state byte for byte.
"""
import inspect
import json
import logging
import os
from unittest.mock import AsyncMock, patch

import pytest


from tests.adapty_v2 import lifetime_matrix as lm
from tests.adapty_v2.adapty_fakes import SERVER_SIDE, build_event, build_request
from tests.fakes.accounts import Accounts
from tests.adapty_v2.lifetime_matrix import Env, TrafficState
from model.account.account import ProfileTier
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.traffic.catalogue import package_factory
from sdk.usecase.use_case import ApplicationError
from usecases.api.subscription import lifetime_policy
from usecases.api.subscription.lifetime_policy import LIFETIME_IGNORED
from usecases.api.subscription.adapty import process as v1_module
from usecases.api.subscription.adapty_v2 import processor as processor_module
from usecases.api.subscription.adapty_v2.handlers.tier_handler import TierHandler

GRANTS = ["dashboard_lifetime_grant", "server_side_lifetime_grant"]
REVOKES = ["dashboard_revoke", "server_side_revoke"]
BLOCKED_EVENTS = sorted({**lm.STORE_EVENTS, **lm.MANUAL_NON_REVOKE_EVENTS})

BASELINE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "non_lifetime_baseline.json")


async def _lifetime_env(monkeypatch, grant: str, start: dict | None = None) -> Env:
    """A user who became LIFETIME through a real manual grant event."""
    env = Env(monkeypatch, Accounts.with_tier(**(start or {})), TrafficState(limit=1000, package_id="bandwidth.default", used=7))
    processed = await env.send(grant)
    assert processed.tier_after == ProfileTier.LIFETIME
    assert env.tier_doc() == {"tier": ProfileTier.LIFETIME.value, "active_until": None, "access_level_id": "premium"}
    assert env.traffic.limit is None
    return env


def _use_case(monkeypatch):
    """The real webhook use case with only its outbound I/O replaced."""
    monkeypatch.setattr(processor_module, "get_herald", lambda: AsyncMock())
    use_case = processor_module.ProcessAdaptyEventV2UseCase()
    use_case.deduplication_service = AsyncMock()
    use_case._apply_referral_logic = AsyncMock()
    use_case._record_partner_sale = AsyncMock()
    return use_case


async def _post(use_case, env: Env, name: str):
    event_type, props = lm.ALL_EVENTS[name]
    response = await use_case.execute(build_request(event_type, env.user_id, **props))
    return response


@pytest.mark.asyncio
class TestStoreEventsNeverChangeLifetime:

    @pytest.mark.parametrize("grant", GRANTS)
    @pytest.mark.parametrize("event_name", BLOCKED_EVENTS)
    async def test_event_leaves_tier_and_traffic_untouched(self, monkeypatch, caplog, grant, event_name):
        env = await _lifetime_env(monkeypatch, grant)
        before = env.frozen()
        user_writes = env.store.writes

        with caplog.at_level(logging.WARNING):
            processed = await env.send(event_name)

        assert env.frozen() == before
        assert env.store.writes == user_writes
        assert processed.tier_before == processed.tier_after == ProfileTier.LIFETIME
        assert processed.action_taken.startswith(LIFETIME_IGNORED)
        assert LIFETIME_IGNORED in processed.metadata.warnings
        assert processed.package_added is None

        stored = await env.store.get_single()
        assert stored.tier.is_life_time and stored.tier.is_premium and not stored.tier.limited_traffic

        ours = [r.getMessage() for r in caplog.records if LIFETIME_IGNORED in r.getMessage()]
        assert ours == [f"{LIFETIME_IGNORED}: user_id={env.user_id}, event_id={processed.event_id}"]

    @pytest.mark.parametrize("grant", GRANTS)
    @pytest.mark.parametrize("event_name", BLOCKED_EVENTS)
    async def test_webhook_acknowledges_with_success(self, monkeypatch, grant, event_name):
        """Through the use case: success, never an error that makes Adapty retry."""
        if event_name == "subscription_paused":
            pytest.skip("rejected by event validation before any processor, for every tier (unchanged)")
        env = await _lifetime_env(monkeypatch, grant)
        before = env.frozen()
        use_case = _use_case(monkeypatch)

        response = await _post(use_case, env, event_name)

        assert bool(response), response.get_error()
        assert response.value.success is True
        assert response.value.action_taken.startswith(LIFETIME_IGNORED)
        assert LIFETIME_IGNORED in response.value.warnings
        assert response.value.user_tier_before == response.value.user_tier_after == ProfileTier.LIFETIME
        assert env.frozen() == before
        # Recorded as processed, with the reason.
        recorded = use_case.deduplication_service.mark_as_processed.await_args.args[1]
        assert recorded["action_taken"].startswith(LIFETIME_IGNORED)
        assert LIFETIME_IGNORED in recorded["warnings"]
        assert recorded["tier_before"] == recorded["tier_after"] == ProfileTier.LIFETIME.value

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_subscription_renews_is_cancelled_expires_and_is_refunded(self, monkeypatch, grant):
        """The production sequence: LIFETIME on top of a live Stripe subscription."""
        subscriber = dict(tier=ProfileTier.SUBSCRIPTION, active_until=lm.FUTURE, access_level_id="basic")
        env = Env(monkeypatch, Accounts.with_tier(**subscriber))
        await env.send(grant)
        assert env.tier_doc()["tier"] == ProfileTier.LIFETIME.value
        before = env.frozen()
        use_case = _use_case(monkeypatch)

        for event_name in (
            "subscription_renewed",
            "store_access_level_active_basic",
            "subscription_renewal_cancelled",
            "billing_issue_detected",
            "subscription_expired",
            "store_access_level_inactive",
            "subscription_refunded",
        ):
            response = await _post(use_case, env, event_name)
            assert response.value.success is True, event_name
            assert env.frozen() == before, event_name

        stored = await env.store.get_single()
        assert stored.tier.tier == ProfileTier.LIFETIME
        assert stored.tier.active_until is None
        assert stored.tier.access_level_id == "premium"
        assert stored.tier.is_premium and stored.tier.is_life_time

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_data_pack_purchase_changes_nothing(self, monkeypatch, grant):
        """Unlimited traffic is not replaced by the pack's finite limit."""
        env = await _lifetime_env(monkeypatch, grant)
        before = env.frozen()

        processed = await env.send("data_pack_purchase")

        assert env.frozen() == before
        assert env.traffic.limit is None
        assert processed.tier_after == ProfileTier.LIFETIME
        assert processed.action_taken == f"{LIFETIME_IGNORED} - non_subscription_purchase not applied"

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_repeated_manual_lifetime_grant_keeps_lifetime(self, monkeypatch, grant):
        env = await _lifetime_env(monkeypatch, grant)
        processed = await env.send(grant)
        assert processed.tier_before == processed.tier_after == ProfileTier.LIFETIME
        assert env.tier_doc() == {"tier": 4, "active_until": None, "access_level_id": "premium"}
        assert env.traffic.limit is None


@pytest.mark.asyncio
class TestLifetimeGrantOfAnotherLevel:

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_basic_lifetime_grant_does_not_lower_lifetime_premium(self, monkeypatch, grant):
        env = await _lifetime_env(monkeypatch, grant)

        processed = await env.send("dashboard_basic_lifetime_grant")

        assert processed.tier_before == processed.tier_after == ProfileTier.LIFETIME
        assert env.tier_doc() == {"tier": 4, "active_until": None, "access_level_id": "premium"}
        assert env.traffic.limit is None
        stored = await env.store.get_single()
        assert stored.tier.is_premium and stored.tier.is_life_time

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_premium_lifetime_grant_raises_lifetime_basic(self, monkeypatch, grant):
        env = Env(monkeypatch, Accounts.with_tier())
        await env.send("dashboard_basic_lifetime_grant")
        assert env.tier_doc()["access_level_id"] == "basic"

        await env.send(grant)

        assert env.tier_doc() == {"tier": 4, "active_until": None, "access_level_id": "premium"}

    async def test_first_lifetime_grant_takes_the_granted_level(self, monkeypatch):
        """Not LIFETIME yet: as before, the grant's own level is stored (also below the current one)."""
        subscriber = dict(tier=ProfileTier.SUBSCRIPTION, active_until=lm.FUTURE, access_level_id="premium")
        env = Env(monkeypatch, Accounts.with_tier(**subscriber))
        await env.send("dashboard_basic_lifetime_grant")
        assert env.tier_doc() == {"tier": 4, "active_until": None, "access_level_id": "basic"}


@pytest.mark.asyncio
class TestManualRevokeEndsLifetime:

    @pytest.mark.parametrize("grant", GRANTS)
    @pytest.mark.parametrize("revoke", REVOKES)
    async def test_inactive_manual_grant_revokes(self, monkeypatch, grant, revoke):
        env = await _lifetime_env(monkeypatch, grant)

        processed = await env.send(revoke)

        assert processed.tier_before == ProfileTier.LIFETIME
        assert processed.tier_after == ProfileTier.FREE
        assert "LIFETIME revoked by an inactive manual grant" in processed.metadata.warnings
        assert env.tier_doc() == {"tier": ProfileTier.FREE.value, "active_until": None, "access_level_id": None}
        assert env.traffic.package_id == package_code(PackageID.DEFAULT)
        assert env.traffic.limit == package_factory(PackageID.DEFAULT).size

    @pytest.mark.parametrize("grant", GRANTS)
    async def test_inactive_manual_basic_does_not_end_lifetime_premium(self, monkeypatch, grant):
        env = await _lifetime_env(monkeypatch, grant)
        before = env.frozen()

        processed = await env.send("dashboard_basic_revoke")

        assert env.frozen() == before
        assert processed.tier_before == processed.tier_after == ProfileTier.LIFETIME
        assert processed.action_taken.startswith(LIFETIME_IGNORED)
        # The revoke of the level they do hold still works afterwards.
        assert (await env.send("dashboard_revoke")).tier_after == ProfileTier.FREE

    @pytest.mark.parametrize("grant", GRANTS)
    @pytest.mark.parametrize("event_name", sorted(lm.STORE_EVENTS_WITH_MANUAL_PRODUCT))
    async def test_store_event_with_a_manual_product_id_does_not_revoke(self, monkeypatch, grant, event_name):
        env = await _lifetime_env(monkeypatch, grant)
        before = env.frozen()

        response = await _post(_use_case(monkeypatch), env, event_name)

        assert response.value.success is True
        assert response.value.action_taken.startswith(LIFETIME_IGNORED)
        assert env.frozen() == before

    async def test_revoke_through_the_webhook_use_case(self, monkeypatch):
        env = await _lifetime_env(monkeypatch, "server_side_lifetime_grant")
        response = await _post(_use_case(monkeypatch), env, "server_side_revoke")
        assert response.value.success is True
        assert response.value.user_tier_after == ProfileTier.FREE
        assert env.tier_doc()["tier"] == ProfileTier.FREE.value

    async def test_revoke_goes_to_free_even_with_a_paid_subscription_behind_it(self, monkeypatch):
        """Documents today's behaviour: no fallback to the subscription (not built)."""
        subscriber = dict(tier=ProfileTier.SUBSCRIPTION, active_until=lm.FUTURE, access_level_id="basic")
        env = Env(monkeypatch, Accounts.with_tier(**subscriber))
        await env.send("dashboard_lifetime_grant")
        await env.send("subscription_renewed")

        await env.send("dashboard_revoke")

        assert env.tier_doc() == {"tier": ProfileTier.FREE.value, "active_until": None, "access_level_id": None}

    @pytest.mark.parametrize("start,revoking_events", [
        (dict(tier=ProfileTier.LIFETIME, access_level_id="premium"), {"dashboard_revoke", "server_side_revoke"}),
        (dict(tier=ProfileTier.LIFETIME, access_level_id="basic"), {"dashboard_basic_revoke"}),
        (dict(tier=ProfileTier.LIFETIME), set()),
        *((start, set()) for start in lm.NON_LIFETIME_STARTS.values()),
    ])
    async def test_only_the_revoke_path_may_pass_revoke_lifetime(self, monkeypatch, start, revoking_events):
        """Of every event on every tier, only the manual revoke of the level held asks to end LIFETIME."""
        downgrade_user = TierHandler.downgrade_user
        asked = []

        async def recording_downgrade(cls, user, tier=ProfileTier.FREE, revoke_lifetime=False):
            asked.append(revoke_lifetime)
            return await downgrade_user(user, tier, revoke_lifetime=revoke_lifetime)

        monkeypatch.setattr(TierHandler, "downgrade_user", classmethod(recording_downgrade))
        # The only other tier write cannot be asked at all.
        assert "revoke_lifetime" not in inspect.signature(TierHandler.set_user_tier).parameters

        asked_by = set()
        for event_name in sorted(lm.ALL_EVENTS):
            asked.clear()
            env = Env(monkeypatch, Accounts.with_tier(**start))
            try:
                await env.send(event_name)
            except ApplicationError:
                pass  # a tier transition the handler rejects; what it was asked is still recorded
            assert all(value is True or value is False for value in asked), event_name
            if True in asked:
                assert asked == [True], event_name
                asked_by.add(event_name)

        assert asked_by == revoking_events


@pytest.mark.asyncio
class TestTierHandlerRefusesToLeaveLifetime:
    """The backstop: a writer that skipped the event check still cannot leave LIFETIME."""

    @pytest.mark.parametrize("tier,active_until", [
        (ProfileTier.SUBSCRIPTION, lm.FUTURE),
        (ProfileTier.CONSUMABLE_ACTIVE, None),
        (ProfileTier.FREE, None),
        (ProfileTier.THIRD, None),
    ])
    async def test_set_user_tier(self, monkeypatch, tier, active_until):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")
        env = Env(monkeypatch, user)
        before = env.frozen()

        result = await TierHandler.set_user_tier(user, tier, active_until, access_level_id="basic")

        assert result == (ProfileTier.LIFETIME, ProfileTier.LIFETIME)
        assert env.frozen() == before
        assert user.tier.tier == ProfileTier.LIFETIME and user.tier.access_level_id == "premium"

    async def test_downgrade_user(self, monkeypatch):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")
        env = Env(monkeypatch, user)
        before = env.frozen()

        assert await TierHandler.downgrade_user(user) == (ProfileTier.LIFETIME, ProfileTier.LIFETIME)
        assert env.frozen() == before

        assert await TierHandler.downgrade_user(user, revoke_lifetime=True) == (ProfileTier.LIFETIME, ProfileTier.FREE)
        assert env.tier_doc()["tier"] == ProfileTier.FREE.value


class TestPolicy:

    @pytest.mark.parametrize("start", sorted(lm.NON_LIFETIME_STARTS))
    @pytest.mark.parametrize("event_name", sorted(lm.ALL_EVENTS))
    def test_never_blocks_a_non_lifetime_user(self, start, event_name):
        user = Accounts.with_tier(**lm.NON_LIFETIME_STARTS[start])
        event_type, props = lm.ALL_EVENTS[event_name]
        assert lifetime_policy.lifetime_blocks_event(user, build_event(event_type, user.uuid, **props)) is False

    @pytest.mark.parametrize("event_name", sorted(lm.ALL_EVENTS))
    def test_lifetime_user(self, event_name):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")
        event_type, props = lm.ALL_EVENTS[event_name]
        blocked = lifetime_policy.lifetime_blocks_event(user, build_event(event_type, user.uuid, **props))
        let_through = set(lm.MANUAL_GRANT_AND_REVOKE_EVENTS) - {"dashboard_basic_revoke"}
        assert blocked is (event_name not in let_through)

    def test_store_event_reusing_inactive_flag_is_not_a_revoke(self):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="basic")
        event_type, props = lm.ALL_EVENTS["store_access_level_inactive"]
        assert lifetime_policy.is_manual_lifetime_revoke(user, build_event(event_type, user.uuid, **props)) is False

    @pytest.mark.parametrize("held,event_name,revokes", [
        ("premium", "dashboard_revoke", True),
        ("premium", "server_side_revoke", True),
        ("basic", "dashboard_basic_revoke", True),
        ("premium", "dashboard_basic_revoke", False),
        ("basic", "dashboard_revoke", False),
        ("basic", "server_side_revoke", False),
        (None, "dashboard_revoke", False),
    ])
    def test_revoke_must_name_the_access_level_the_lifetime_carries(self, held, event_name, revokes):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id=held)
        event_type, props = lm.ALL_EVENTS[event_name]
        event = build_event(event_type, user.uuid, **props)
        assert lifetime_policy.is_manual_lifetime_revoke(user, event) is revokes
        assert lifetime_policy.lifetime_blocks_event(user, event) is (not revokes)

    @pytest.mark.parametrize("event_name", sorted(lm.STORE_EVENTS_WITH_MANUAL_PRODUCT))
    def test_manual_product_id_from_another_store_is_not_a_manual_event(self, event_name):
        """The catalogue indexes the dashboard product ids under every store."""
        from duality_config.catalog import InstalledConfig
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")
        event_type, props = lm.ALL_EVENTS[event_name]
        event = build_event(event_type, user.uuid, **props)
        if props["vendor_product_id"] != SERVER_SIDE:
            resolved = InstalledConfig.catalog().resolve_product(
                props["vendor_product_id"], props["store"], props.get("base_plan_id")
            )
            assert resolved is not None and resolved.is_manual_grant
        assert lifetime_policy.is_manual_grant_event(event) is False
        assert lifetime_policy.is_manual_lifetime_revoke(user, event) is False
        assert lifetime_policy.lifetime_blocks_event(user, event) is True

    @pytest.mark.parametrize("tier,held,granted,stored", [
        (ProfileTier.LIFETIME, "premium", "basic", "premium"),
        (ProfileTier.LIFETIME, "basic", "premium", "premium"),
        (ProfileTier.LIFETIME, "premium", "premium", "premium"),
        (ProfileTier.LIFETIME, "premium", "vip", "premium"),
        (ProfileTier.LIFETIME, "premium", None, "premium"),
        (ProfileTier.LIFETIME, None, "basic", "basic"),
        (ProfileTier.SUBSCRIPTION, "premium", "basic", "basic"),
        (ProfileTier.FREE, None, "basic", "basic"),
    ])
    def test_lifetime_grant_never_lowers_the_access_level(self, tier, held, granted, stored):
        active_until = lm.FUTURE if tier == ProfileTier.SUBSCRIPTION else None
        user = Accounts.with_tier(tier=tier, active_until=active_until, access_level_id=held)
        assert lifetime_policy.lifetime_grant_access_level(user, granted) == stored


@pytest.mark.asyncio
class TestNonLifetimeUsersUnchanged:

    async def test_every_event_on_every_other_tier_matches_production(self, monkeypatch):
        """
        Regression matrix: 39 events x 7 non-LIFETIME starting tiers. The expected
        outcomes were recorded from commit 06d3658 (production, before this change)
        with `lifetime_matrix.py --src`.
        """
        with open(BASELINE_PATH) as f:
            baseline = json.load(f)

        current = json.loads(json.dumps(await lm.run_non_lifetime_matrix(monkeypatch)))

        assert len(current) == len(lm.NON_LIFETIME_STARTS) * len(lm.ALL_EVENTS) == 273
        assert set(current) == set(baseline)
        differing = [case for case in current if current[case] != baseline[case]]
        assert differing == []


@pytest.mark.asyncio
class TestLegacyV1Endpoint:
    """`/v1/payment/event/adapty` is still routed and has its own tier writes."""

    async def _run(self, monkeypatch, user, event_name):
        env = Env(monkeypatch, user)
        traffic = AsyncMock()
        monkeypatch.setattr(v1_module, "get_user_storage", lambda: env.store)
        monkeypatch.setattr(v1_module, "get_herald", lambda: AsyncMock())
        monkeypatch.setattr(v1_module, "UserTrafficInterface", lambda user_id: traffic)
        monkeypatch.setattr(v1_module.ProcessAdaptyEventUseCase, "_apply_referral_logic", AsyncMock())
        event_type, props = lm.ALL_EVENTS[event_name]
        request = v1_module.ProcessAdaptyEventRequest(event=build_event(event_type, user.uuid, **props))
        response = await v1_module.ProcessAdaptyEventUseCase().execute(request)
        return env, traffic, response

    @pytest.mark.parametrize("event_name", ["subscription_renewed", "subscription_expired", "trial_expired",
                                            "data_pack_purchase", "store_access_level_inactive"])
    async def test_lifetime_user_is_not_changed(self, monkeypatch, event_name):
        user = Accounts.with_tier(tier=ProfileTier.LIFETIME, access_level_id="premium")
        before = json.dumps(user.serialize()["tier"], sort_keys=True)

        env, traffic, response = await self._run(monkeypatch, user, event_name)

        assert bool(response) and response.value.success is True
        assert json.dumps(env.tier_doc(), sort_keys=True) == before
        assert env.store.writes == 0
        assert traffic.mock_calls == []

    async def test_other_tiers_reach_the_legacy_code_as_before(self, monkeypatch):
        """
        Not LIFETIME: the request goes on into the legacy code exactly as before.
        (On 06d3658 that code fails on `request.event_type` for every event, so this
        endpoint writes nothing; pinned here so a change to that is noticed.)
        """
        user = Accounts.with_tier(tier=ProfileTier.SUBSCRIPTION, active_until=lm.FUTURE)
        env, traffic, response = await self._run(monkeypatch, user, "subscription_expired")
        assert not bool(response)
        assert "event_type" in str(response.get_error())
        assert env.store.writes == 0


@pytest.mark.asyncio
class TestTrafficGuard:
    """UserTrafficInterface.add_package: every non-Adapty traffic writer goes through it."""

    def _interface(self, user):
        with patch("interfaces.user.base.get_herald", return_value=AsyncMock()), \
             patch("interfaces.user.base.cache_storage", return_value=AsyncMock()):
            from interfaces.user.traffic import UserTrafficInterface
            interface = UserTrafficInterface(user_id=user.uuid)
        interface._user_account = user
        for name in ("set_limit", "extend_limit", "reset_traffic", "set_next_reset", "set_unlimited",
                     "total_used", "current_limit", "notify_user", "send_telegram"):
            setattr(interface, name, AsyncMock(return_value=0))
        interface.is_suspended = AsyncMock(return_value=False)
        return interface

    @pytest.mark.parametrize("as_new", [True, False])
    async def test_finite_package_is_not_applied_to_a_lifetime_user(self, as_new):
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.LIFETIME))
        interface.current_limit = AsyncMock(return_value=None)

        await interface.add_package(package_factory(PackageID.DEFAULT), as_new=as_new)

        interface.set_limit.assert_not_awaited()
        interface.extend_limit.assert_not_awaited()
        interface.reset_traffic.assert_not_awaited()
        interface.set_next_reset.assert_not_awaited()
        # Already unlimited: nothing to restore, no reset of usage, no notification.
        interface.set_unlimited.assert_not_awaited()

    @pytest.mark.parametrize("as_new", [True, False])
    async def test_lifetime_user_on_a_finite_limit_gets_unlimited_back(self, as_new):
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.LIFETIME))
        interface.current_limit = AsyncMock(return_value=package_factory(PackageID.SMALL).size)

        await interface.add_package(package_factory(PackageID.DEFAULT), as_new=as_new)

        interface.set_unlimited.assert_awaited_once()
        interface.set_limit.assert_not_awaited()
        interface.extend_limit.assert_not_awaited()

    @pytest.mark.parametrize("held", [PackageID.SMALL, PackageID.LARGE, PackageID.DEFAULT])
    @pytest.mark.parametrize("default_limit_enabled", [True, False])
    async def test_scheduled_reset_restores_unlimited_for_a_lifetime_user(self, held, default_limit_enabled):
        """An admin-assigned finite package: its reset gives unlimited back instead of nothing."""
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.LIFETIME))
        interface.current_limit = AsyncMock(return_value=package_factory(held).size)
        interface.current_package = AsyncMock(return_value=package_factory(held))

        with patch("interfaces.user.traffic.Settings") as settings:
            settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = default_limit_enabled
            await interface.process_scheduled_reset()

        interface.set_unlimited.assert_awaited_once()
        interface.set_limit.assert_not_awaited()
        interface.extend_limit.assert_not_awaited()

    async def test_scheduled_reset_lifts_a_suspension_left_by_the_finite_limit(self):
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.LIFETIME))
        interface.current_limit = AsyncMock(return_value=None)
        interface.is_suspended = AsyncMock(return_value=True)
        await interface.process_scheduled_reset()
        interface.set_unlimited.assert_awaited_once()

    async def test_scheduled_reset_of_other_tiers_is_unchanged(self):
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.FREE))
        interface.current_package = AsyncMock(return_value=package_factory(PackageID.DEFAULT))
        with patch("interfaces.user.traffic.Settings") as settings:
            settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = True
            await interface.process_scheduled_reset()
        interface.set_limit.assert_awaited_once()
        interface.set_unlimited.assert_not_awaited()

    async def test_explicit_admin_action_still_applies(self):
        interface = self._interface(Accounts.with_tier(tier=ProfileTier.LIFETIME))
        await interface.add_package(package_factory(PackageID.SMALL), as_new=True, override_lifetime=True)
        interface.set_limit.assert_awaited_once()

    @pytest.mark.parametrize("tier", [ProfileTier.FREE, ProfileTier.SUBSCRIPTION, ProfileTier.CONSUMABLE_ACTIVE])
    async def test_other_tiers_are_unaffected(self, tier):
        interface = self._interface(Accounts.with_tier(tier=tier))
        await interface.add_package(package_factory(PackageID.DEFAULT), as_new=True)
        interface.set_limit.assert_awaited_once()
        interface.reset_traffic.assert_awaited_once()

    async def test_unknown_account_is_treated_as_not_lifetime(self):
        interface = self._interface(Accounts.with_tier())
        interface._user_account = None
        interface.lazy_user_account = AsyncMock(side_effect=RuntimeError("no account"))
        await interface.add_package(package_factory(PackageID.WELCOME), as_new=True)
        interface.set_limit.assert_awaited_once()
