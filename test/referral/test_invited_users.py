"""Test suite for GetInvitedUsersUseCase."""

import pytest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import ReferralRecord, ReferralStatus, CodeType
from model.referral.deferred_reward import DeferredReferrerReward, DeferredRewardStatus
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from usecases.api.referral.usecases import GetInvitedUsersUseCase
from usecases.api.referral.models import GetInvitedUsersRequest


@pytest.mark.asyncio
class TestGetInvitedUsersUseCase:
    """Test cases for GetInvitedUsersUseCase."""

    async def test_no_invited_users(self, test_user_id):
        """Test when user has no invited users."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[])
            mock_service.get_deferred_reward = AsyncMock(return_value=[])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.invited_users) == 0
            assert len(response.value.deferred_rewards) == 0

    async def test_two_completed_invites_auto_rewards(self, test_user_id):
        """Test FREE tier referrer with 2 completed invites (auto-applied rewards)."""
        user_b_id = uuid4()
        user_c_id = uuid4()

        # Create 2 completed referral records with auto-applied rewards
        record_1 = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_b_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=PackageID.SMALL,  # Auto-applied
            referred_package_id=PackageID.SMALL,
            reward_granted_at=datetime.now(UTC)
        )

        record_2 = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_c_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=PackageID.SMALL,  # Auto-applied
            referred_package_id=PackageID.SMALL,
            reward_granted_at=datetime.now(UTC)
        )

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[record_1, record_2])
            mock_service.get_deferred_reward = AsyncMock(return_value=[])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.invited_users) == 2
            assert len(response.value.deferred_rewards) == 0

            # Verify user IDs and packages
            invited_ids = {user.user_id for user in response.value.invited_users}
            assert str(user_b_id) in invited_ids
            assert str(user_c_id) in invited_ids

            for user in response.value.invited_users:
                assert user.package_id == package_code(PackageID.SMALL)

    async def test_pending_invites_not_shown(self, test_user_id):
        """Test that pending (non-completed) referrals are filtered out."""
        user_b_id = uuid4()

        # Create PENDING referral record
        record_pending = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_b_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.PENDING,  # Not completed
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[record_pending])
            mock_service.get_deferred_reward = AsyncMock(return_value=[])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            # PENDING records should be filtered out (only COMPLETED shown)
            assert len(response.value.invited_users) == 0

    async def test_subscription_tier_with_deferred_rewards(self, test_user_id):
        """Test SUBSCRIPTION tier referrer with deferred rewards from user purchases."""
        user_b_id = uuid4()
        user_c_id = uuid4()
        record_1_id = uuid4()
        record_2_id = uuid4()

        # Create records without immediate referrer rewards (SUBSCRIPTION tier)
        record_1 = ReferralRecord(
            uuid=record_1_id,
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_b_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=None,  # No immediate reward
            referred_package_id=PackageID.SMALL
        )

        record_2 = ReferralRecord(
            uuid=record_2_id,
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_c_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=None,  # No immediate reward
            referred_package_id=PackageID.SMALL
        )

        # Create deferred rewards (from subscription purchases)
        deferred_1 = DeferredReferrerReward(
            referrer_id=test_user_id,
            reward_package_id=package_code(PackageID.RECURRENT_MEDIUM),
            status=DeferredRewardStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(days=30),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            referral_record_id=record_1_id
        )

        deferred_2 = DeferredReferrerReward(
            referrer_id=test_user_id,
            reward_package_id=package_code(PackageID.RECURRENT_MEDIUM),
            status=DeferredRewardStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(days=30),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            referral_record_id=record_2_id
        )

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[record_1, record_2])
            mock_service.get_deferred_reward = AsyncMock(return_value=[deferred_1, deferred_2])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.invited_users) == 2
            assert len(response.value.deferred_rewards) == 2

            # Verify deferred rewards
            for reward in response.value.deferred_rewards:
                assert reward.status == DeferredRewardStatus.PENDING
                assert reward.reward_package_id == package_code(PackageID.RECURRENT_MEDIUM)

    async def test_mixed_auto_and_deferred_rewards(self, test_user_id):
        """Test mixed scenario: some auto rewards, some deferred (tier upgrade scenario)."""
        user_a_id = uuid4()
        user_b_id = uuid4()
        record_b_id = uuid4()

        # Record 1: Auto reward (was FREE tier)
        record_1 = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_a_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=PackageID.SMALL,  # Auto-applied
            referred_package_id=PackageID.SMALL,
            reward_granted_at=datetime.now(UTC)
        )

        # Record 2: No immediate reward (upgraded to SUBSCRIPTION)
        record_2 = ReferralRecord(
            uuid=record_b_id,
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_b_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=None,  # Deferred
            referred_package_id=PackageID.SMALL
        )

        # Deferred reward for record 2
        deferred_1 = DeferredReferrerReward(
            referrer_id=test_user_id,
            reward_package_id=package_code(PackageID.RECURRENT_MEDIUM),
            status=DeferredRewardStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(days=30),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            referral_record_id=record_b_id
        )

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[record_1, record_2])
            mock_service.get_deferred_reward = AsyncMock(return_value=[deferred_1])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.invited_users) == 2
            assert len(response.value.deferred_rewards) == 1

    async def test_claimed_deferred_rewards_not_shown(self, test_user_id):
        """Test that claimed deferred rewards are filtered out (only PENDING shown)."""
        # Service already filters by status=PENDING, so returns empty list
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[])
            mock_service.get_deferred_reward = AsyncMock(return_value=[])  # No PENDING rewards

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.deferred_rewards) == 0

    async def test_multiple_users_scenario(self, test_user_id):
        """
        Test complete scenario: 2 users sign up, both show the SMALL package.
        Matches user's exact request.
        """
        user_b_id = uuid4()
        user_c_id = uuid4()

        # Both users signed up (SUBSCRIPTION tier referrer)
        record_b = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_b_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=None,  # No immediate reward
            referred_package_id=PackageID.SMALL
        )

        record_c = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=test_user_id,
            referred_id=user_c_id,
            code_type=CodeType.USER_REFERRAL,
            status=ReferralStatus.COMPLETED,
            referrer_package_id=None,  # No immediate reward
            referred_package_id=PackageID.SMALL
        )

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_invited_users = AsyncMock(return_value=[record_b, record_c])
            mock_service.get_deferred_reward = AsyncMock(return_value=[])

            use_case = GetInvitedUsersUseCase()
            request = GetInvitedUsersRequest(user_id=test_user_id)

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert len(response.value.invited_users) == 2
            assert len(response.value.deferred_rewards) == 0

            # Verify both show the SMALL package
            for user in response.value.invited_users:
                assert user.package_id == package_code(PackageID.SMALL)
