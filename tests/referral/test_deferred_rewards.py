"""Test suite for ClaimDeferredRewardUseCase."""

import pytest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from datetime import datetime, UTC, timedelta

from model.referral.deferred_reward import DeferredReferrerReward, DeferredRewardStatus
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from usecases.api.referral.usecases import ClaimDeferredRewardUseCase
from usecases.api.referral.models import ClaimDeferredRewardRequest
from sdk.usecase.exception import ApplicationError

# What the service raises for a reward it cannot claim: unknown, not the user's, claimed or expired.
NOT_FOUND = ApplicationError(message="Deferred reward not found")


def claimed(user_id, package_id: PackageID) -> DeferredReferrerReward:
    """A package reward of ``user_id`` as the service answers it claimed."""
    return DeferredReferrerReward(referrer_id=user_id, reward_package_id=package_code(package_id),
                                  status=DeferredRewardStatus.CLAIMED)


@pytest.mark.asyncio
class TestClaimDeferredRewardUseCase:
    """Test cases for ClaimDeferredRewardUseCase."""

    async def test_claim_pending_reward_success(self, test_user_id):
        """Test successfully claiming a pending deferred reward."""
        reward_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            # Service returns the reward as claimed
            mock_service.claim_single_deferred_reward = AsyncMock(
                return_value=claimed(test_user_id, PackageID.RECURRENT_MEDIUM)
            )

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.success is True
            assert response.value.reward_package_id == package_code(PackageID.RECURRENT_MEDIUM)
            assert str(response.value.user_id) == str(test_user_id)

            # Verify service was called with correct parameters
            mock_service.claim_single_deferred_reward.assert_called_once_with(reward_id, test_user_id)

    async def test_claim_nonexistent_reward(self, test_user_id):
        """Test claiming a reward that doesn't exist."""
        reward_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.claim_single_deferred_reward = AsyncMock(side_effect=NOT_FOUND)

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id
            )

            # Should raise ApplicationError
            with pytest.raises(ApplicationError) as exc_info:
                await use_case.__execute__(request)

            assert "Deferred reward not found" in str(exc_info.value.message)

    async def test_claim_already_claimed_reward(self, test_user_id):
        """Test claiming a reward that was already claimed."""
        reward_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            # Service returns None for already claimed rewards
            mock_service.claim_single_deferred_reward = AsyncMock(side_effect=NOT_FOUND)

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id
            )

            with pytest.raises(ApplicationError) as exc_info:
                await use_case.__execute__(request)

            assert "Deferred reward not found" in str(exc_info.value.message)

    async def test_claim_expired_reward(self, test_user_id):
        """Test claiming an expired reward."""
        reward_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            # Service returns None for expired rewards
            mock_service.claim_single_deferred_reward = AsyncMock(side_effect=NOT_FOUND)

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id
            )

            with pytest.raises(ApplicationError) as exc_info:
                await use_case.__execute__(request)

            assert "Deferred reward not found" in str(exc_info.value.message)

    async def test_claim_unauthorized_user(self, test_user_id):
        """Test user trying to claim another user's reward."""
        reward_id = uuid4()
        wrong_user_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            # Service returns None when user doesn't own the reward
            mock_service.claim_single_deferred_reward = AsyncMock(side_effect=NOT_FOUND)

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=wrong_user_id,
                deferred_reward_id=reward_id
            )

            with pytest.raises(ApplicationError) as exc_info:
                await use_case.__execute__(request)

            assert "Deferred reward not found" in str(exc_info.value.message)

    async def test_claim_recurrent_medium_package(self, test_user_id):
        """Test claiming a RECURRENT_MEDIUM (1 month) package."""
        reward_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.claim_single_deferred_reward = AsyncMock(
                return_value=claimed(test_user_id, PackageID.RECURRENT_MEDIUM)
            )

            use_case = ClaimDeferredRewardUseCase()
            request = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.success is True
            assert response.value.reward_package_id == package_code(PackageID.RECURRENT_MEDIUM)

    async def test_claim_multiple_rewards_sequentially(self, test_user_id):
        """Test claiming multiple rewards one after another."""
        reward_id_1 = uuid4()
        reward_id_2 = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.claim_single_deferred_reward = AsyncMock(
                return_value=claimed(test_user_id, PackageID.RECURRENT_MEDIUM)
            )

            use_case = ClaimDeferredRewardUseCase()

            # Claim first reward
            request_1 = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id_1
            )
            response_1 = await use_case.__execute__(request_1)

            assert not response_1.has_errors()
            assert response_1.value.success is True

            # Claim second reward
            request_2 = ClaimDeferredRewardRequest(
                user_id=test_user_id,
                deferred_reward_id=reward_id_2
            )
            response_2 = await use_case.__execute__(request_2)

            assert not response_2.has_errors()
            assert response_2.value.success is True

            # Verify both calls were made
            assert mock_service.claim_single_deferred_reward.call_count == 2
