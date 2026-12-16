"""Regression tests: referral rewards must not clobber unlimited traffic.

Users with an active SUBSCRIPTION or LIFETIME tier have no UserLimit entry
(unlimited traffic). Applying a reward traffic package to them used to call
set_limit() and downgrade unlimited to the package size (SMALL's).
"""

import pytest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from datetime import datetime, UTC, timedelta

from model.account.account import ProfileTier
from model.referral.deferred_reward import DeferredReferrerReward, DeferredRewardStatus
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from usecases.api.referral.service import ReferralService
from usecases.api.referral.exceptions import RewardUnavailableForUnlimitedTraffic
from tests.fakes.accounts import Accounts


def patch_user_storage(*users):
    """Patch the service user storage to return the given users in order."""
    storage = AsyncMock()
    storage.get_single = AsyncMock(side_effect=list(users))
    return patch(
        'usecases.api.referral.service.get_user_storage',
        return_value=storage
    )


@pytest.mark.asyncio
class TestGrantTrafficReward:
    """Test cases for the unlimited traffic guard in grant_traffic_reward."""

    async def test_skips_active_subscription_user(self, setup_traffic_interface_mock):
        """Active SUBSCRIPTION user keeps unlimited traffic: no package applied."""
        service = ReferralService()
        user = Accounts.with_tier(ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=30))

        with patch_user_storage(user):
            granted = await service.grant_traffic_reward(user.uuid, PackageID.SMALL)

        assert granted is False
        setup_traffic_interface_mock.add_package.assert_not_called()

    async def test_skips_lifetime_user(self, setup_traffic_interface_mock):
        """LIFETIME user keeps unlimited traffic: no package applied."""
        service = ReferralService()
        user = Accounts.with_tier(ProfileTier.LIFETIME)

        with patch_user_storage(user):
            granted = await service.grant_traffic_reward(user.uuid, PackageID.SMALL)

        assert granted is False
        setup_traffic_interface_mock.add_package.assert_not_called()

    async def test_applies_reward_to_free_user(self, setup_traffic_interface_mock):
        """FREE user gets the reward package as before."""
        service = ReferralService()
        user = Accounts.with_tier(ProfileTier.FREE)

        with patch_user_storage(user):
            granted = await service.grant_traffic_reward(user.uuid, PackageID.SMALL)

        assert granted is True
        setup_traffic_interface_mock.add_package.assert_called_once()
        assert setup_traffic_interface_mock.add_package.call_args.kwargs.get('as_new') is False

    async def test_applies_reward_to_expired_subscription_user(self, setup_traffic_interface_mock):
        """Expired SUBSCRIPTION user has limited traffic again: reward applies."""
        service = ReferralService()
        user = Accounts.with_tier(ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) - timedelta(days=1))

        with patch_user_storage(user):
            granted = await service.grant_traffic_reward(user.uuid, PackageID.SMALL)

        assert granted is True
        setup_traffic_interface_mock.add_package.assert_called_once()

    async def test_applies_reward_when_user_not_found(self, setup_traffic_interface_mock):
        """Unknown user is not treated as unlimited: reward applies as before."""
        service = ReferralService()

        with patch_user_storage(None):
            granted = await service.grant_traffic_reward(uuid4(), PackageID.SMALL)

        assert granted is True
        setup_traffic_interface_mock.add_package.assert_called_once()


@pytest.mark.asyncio
class TestDistributeRewardsUnlimitedGuard:
    """Test cases for distribute_rewards with unlimited traffic users."""

    async def test_stale_referrer_reward_does_not_clobber_unlimited(self, setup_traffic_interface_mock):
        """
        The reported bug: a code created while the referrer was FREE keeps
        referrer_package_id=SMALL. After the referrer buys an unlimited
        subscription, using their code must not set SMALL's limit on them.
        """
        service = ReferralService()
        referred = Accounts.with_tier(ProfileTier.FREE)
        referrer = Accounts.with_tier(ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=30))

        # distribute_rewards resolves the referred user first, then the referrer
        with patch_user_storage(referred, referrer):
            await service.distribute_rewards(
                referred_id=referred.uuid,
                referrer_id=referrer.uuid,
                referred_reward=PackageID.SMALL,
                referrer_reward=PackageID.SMALL
            )

        # Only the referred (FREE) user receives a package
        setup_traffic_interface_mock.add_package.assert_called_once()

    async def test_subscribed_referred_user_keeps_unlimited(self, setup_traffic_interface_mock):
        """A referred user with an active subscription must not be downgraded."""
        service = ReferralService()
        referred = Accounts.with_tier(ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=30))
        referrer = Accounts.with_tier(ProfileTier.FREE)

        with patch_user_storage(referred, referrer):
            await service.distribute_rewards(
                referred_id=referred.uuid,
                referrer_id=referrer.uuid,
                referred_reward=PackageID.SMALL,
                referrer_reward=PackageID.SMALL
            )

        # Only the referrer (FREE) user receives a package
        setup_traffic_interface_mock.add_package.assert_called_once()

    async def test_both_free_users_get_rewards(self, setup_traffic_interface_mock):
        """Both users on limited tiers still receive their rewards."""
        service = ReferralService()
        referred = Accounts.with_tier(ProfileTier.FREE)
        referrer = Accounts.with_tier(ProfileTier.FREE)

        with patch_user_storage(referred, referrer):
            await service.distribute_rewards(
                referred_id=referred.uuid,
                referrer_id=referrer.uuid,
                referred_reward=PackageID.SMALL,
                referrer_reward=PackageID.SMALL
            )

        assert setup_traffic_interface_mock.add_package.call_count == 2


@pytest.mark.asyncio
class TestClaimDeferredRewardUnlimitedGuard:
    """Test cases for claiming deferred rewards with unlimited traffic."""

    def make_pending_reward(self, referrer_id):
        return DeferredReferrerReward(
            referrer_id=referrer_id,
            reward_package_id=package_code(PackageID.RECURRENT_MEDIUM),
            expires_at=datetime.now(UTC) + timedelta(days=30),
            updated_at=datetime.now(UTC),
            status=DeferredRewardStatus.PENDING,
            referral_record_id=uuid4()
        )

    async def test_claim_blocked_while_unlimited(self, setup_traffic_interface_mock):
        """Claiming while subscribed raises and keeps the reward pending."""
        service = ReferralService()
        referrer = Accounts.with_tier(ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=30))
        deferred = self.make_pending_reward(referrer.uuid)

        deferred_storage = AsyncMock()
        deferred_storage.get_single = AsyncMock(return_value=deferred)

        with patch('usecases.api.referral.service.get_deferred_reward_storage', return_value=deferred_storage), \
             patch_user_storage(referrer):
            with pytest.raises(RewardUnavailableForUnlimitedTraffic):
                await service.claim_single_deferred_reward(deferred.uuid, referrer.uuid)

        setup_traffic_interface_mock.add_package.assert_not_called()
        deferred_storage.update.assert_not_called()
        assert deferred.status == DeferredRewardStatus.PENDING

    async def test_claim_succeeds_for_limited_user(self, setup_traffic_interface_mock):
        """A user back on a limited tier can claim the deferred reward."""
        service = ReferralService()
        referrer = Accounts.with_tier(ProfileTier.FREE)
        deferred = self.make_pending_reward(referrer.uuid)
        deferred.referral_record_id = None  # skip record bookkeeping in this test

        deferred_storage = AsyncMock()
        deferred_storage.get_single = AsyncMock(return_value=deferred)

        with patch('usecases.api.referral.service.get_deferred_reward_storage', return_value=deferred_storage), \
             patch_user_storage(referrer):
            claimed = await service.claim_single_deferred_reward(deferred.uuid, referrer.uuid)

        assert claimed.reward_package_id == package_code(PackageID.RECURRENT_MEDIUM)
        setup_traffic_interface_mock.add_package.assert_called_once()
        assert deferred.status == DeferredRewardStatus.CLAIMED
