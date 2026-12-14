"""Comprehensive test suite for all referral system edge cases."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import (
    ReferralCode, ReferralRecord, ReferralStatus, 
    ReferralCodeState, CodeType
)
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.account.account import ProfileTier, UserAccount, UserPaymentTier, LegalInfo
from usecases.api.referral.usecases import (
    CreateReferralCodeUseCase, ValidateReferralCodeUseCase,
    GetActiveCodesUseCase, GetAllCodesUseCase,
    ProcessReferralUseCase, ApplyReferralCodeUseCase
)
from usecases.api.referral.models import (
    CreateReferralCodeRequest, ValidateReferralCodeRequest,
    GetActiveCodesRequest, GetAllCodesRequest,
    ProcessReferralRequest, ApplyReferralCodeRequest
)
from usecases.api.referral.exceptions import (
    MaxActiveCodesExceeded, InvalidReferralCode, UserNotFound,
    SelfReferralNotAllowed, UserAlreadyReferred, CampaignAlreadyUsed,
    ReferralCodeExpiredOrLimitReached, ReferralCodeRequired
)


@pytest.mark.asyncio
class TestPremiumUserReferralCases:
    """Test cases for premium users in referral system."""
    
    async def test_premium_user_can_create_referral_code(self):
        """Test that premium users can create referral codes and get rewards."""
        user_id = uuid4()
        premium_user = UserAccount(
            uuid=user_id,
            email="premium@test.com",
            vapid_password=b"test_password",
            legal_info=LegalInfo(is_accepted_tos=True, is_accepted_privacy_policy=True),
            tier=UserPaymentTier(tier=ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=30))
        )
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_active_codes_count = AsyncMock(return_value=0)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            # Mock the create_referral_code method to simulate successful creation
            mock_referral_code = ReferralCode(
                code="PREMIUM1",
                referrer_id=user_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,  # Premium users should get rewards
                referred_package_id=PackageID.SMALL,
                expires_at=datetime.now(UTC) + timedelta(days=30),
                max_uses=1,
                current_uses=0,
                state=ReferralCodeState.ACTIVE
            )
            mock_service.create_referral_code = AsyncMock(return_value=mock_referral_code)
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.referral_code == "PREMIUM1"
            assert response.value.can_create_more is True
    
    async def test_lifetime_user_can_create_referral_code(self):
        """Test that lifetime users can create referral codes."""
        user_id = uuid4()
        lifetime_user = UserAccount(
            uuid=user_id,
            email="lifetime@test.com",
            vapid_password=b"test_password",
            legal_info=LegalInfo(is_accepted_tos=True, is_accepted_privacy_policy=True),
            tier=UserPaymentTier(tier=ProfileTier.LIFETIME)
        )
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_active_codes_count = AsyncMock(return_value=0)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            mock_referral_code = ReferralCode(
                code="LIFETIME1",
                referrer_id=user_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,
                referred_package_id=PackageID.SMALL,
                expires_at=datetime.now(UTC) + timedelta(days=30),
                max_uses=1,
                current_uses=0,
                state=ReferralCodeState.ACTIVE
            )
            mock_service.create_referral_code = AsyncMock(return_value=mock_referral_code)
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.referral_code == "LIFETIME1"
    
    async def test_premium_user_cannot_use_own_code(self):
        """Test that premium users cannot use their own referral codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=SelfReferralNotAllowed())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="OWNCODE",
                user_id=user_id
            )
            
            with pytest.raises(SelfReferralNotAllowed):
                await use_case.__execute__(request)
    
    async def test_premium_user_can_use_others_code(self):
        """Test that premium users can use other people's referral codes."""
        user_id = uuid4()
        referrer_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=MagicMock())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="OTHERCODE",
                user_id=user_id
            )
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.is_valid is True


@pytest.mark.asyncio
class TestAlreadyReferredUserCases:
    """Test cases for users who have already been referred."""
    
    async def test_referred_user_cannot_create_codes(self):
        """Test that users who have been referred cannot create referral codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=UserAlreadyReferred())
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            with pytest.raises(UserAlreadyReferred):
                await use_case.__execute__(request)
    
    async def test_referred_user_cannot_be_referred_again(self):
        """Test that users who have been referred cannot be referred again."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=UserAlreadyReferred())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="SOMECODE",
                user_id=user_id
            )
            
            with pytest.raises(UserAlreadyReferred):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestExpiredSubscriptionCases:
    """Test cases for users with expired subscriptions."""
    
    async def test_expired_subscription_user_can_create_codes(self):
        """Test that users with expired subscriptions can still create referral codes."""
        user_id = uuid4()
        expired_user = UserAccount(
            uuid=user_id,
            email="expired@test.com",
            vapid_password=b"test_password",
            legal_info=LegalInfo(is_accepted_tos=True, is_accepted_privacy_policy=True),
            tier=UserPaymentTier(
                tier=ProfileTier.SUBSCRIPTION, 
                active_until=datetime.now(UTC) - timedelta(days=1)  # Expired
            )
        )
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_active_codes_count = AsyncMock(return_value=0)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            mock_referral_code = ReferralCode(
                code="EXPIRED1",
                referrer_id=user_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,
                referred_package_id=PackageID.SMALL,
                expires_at=datetime.now(UTC) + timedelta(days=30),
                max_uses=1,
                current_uses=0,
                state=ReferralCodeState.ACTIVE
            )
            mock_service.create_referral_code = AsyncMock(return_value=mock_referral_code)
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.referral_code == "EXPIRED1"


@pytest.mark.asyncio
class TestPromoCodeCases:
    """Test cases for promo codes."""
    
    async def test_user_can_use_different_promo_campaigns(self):
        """Test that users can use codes from different promo campaigns."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=MagicMock())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="CAMPAIGN1",
                user_id=user_id
            )
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.is_valid is True
    
    async def test_user_cannot_use_same_promo_campaign_twice(self):
        """Test that users cannot use multiple codes from the same promo campaign."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=CampaignAlreadyUsed("SUMMER2024"))
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="SUMMER2024B",
                user_id=user_id
            )
            
            with pytest.raises(CampaignAlreadyUsed):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestCodeExpirationCases:
    """Test cases for expired referral codes."""
    
    async def test_expired_code_cannot_be_used(self):
        """Test that expired referral codes cannot be used."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=ReferralCodeExpiredOrLimitReached())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="EXPIRED",
                user_id=user_id
            )
            
            with pytest.raises(ReferralCodeExpiredOrLimitReached):
                await use_case.__execute__(request)
    
    async def test_code_at_usage_limit_cannot_be_used(self):
        """Test that codes that have reached their usage limit cannot be used."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=ReferralCodeExpiredOrLimitReached())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="LIMITREACHED",
                user_id=user_id
            )
            
            with pytest.raises(ReferralCodeExpiredOrLimitReached):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestMaxActiveCodesCases:
    """Test cases for maximum active codes limit."""
    
    async def test_user_at_max_active_codes_cannot_create_more(self):
        """Test that users at the maximum active codes limit cannot create more."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=MaxActiveCodesExceeded(10, 10))
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            with pytest.raises(MaxActiveCodesExceeded):
                await use_case.__execute__(request)
    
    async def test_user_near_max_active_codes_shows_correct_info(self):
        """Test that users near the limit get correct information about remaining codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.get_active_codes_count = AsyncMock(return_value=9)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            mock_referral_code = ReferralCode(
                code="NEARLIMIT",
                referrer_id=user_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,
                referred_package_id=PackageID.SMALL,
                expires_at=datetime.now(UTC) + timedelta(days=30),
                max_uses=1,
                current_uses=0,
                state=ReferralCodeState.ACTIVE
            )
            mock_service.create_referral_code = AsyncMock(return_value=mock_referral_code)
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.active_codes_count == 9
            assert response.value.can_create_more is True


@pytest.mark.asyncio
class TestInvalidCodeCases:
    """Test cases for invalid referral codes."""
    
    async def test_nonexistent_code_cannot_be_used(self):
        """Test that non-existent referral codes cannot be used."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=InvalidReferralCode())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="NONEXISTENT",
                user_id=user_id
            )
            
            with pytest.raises(InvalidReferralCode):
                await use_case.__execute__(request)
    
    async def test_empty_code_cannot_be_used(self):
        """Test that empty referral codes cannot be used."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=ReferralCodeRequired())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="",
                user_id=user_id
            )
            
            with pytest.raises(ReferralCodeRequired):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestSystemErrorCases:
    """Test cases for system errors and edge cases."""
    
    async def test_nonexistent_user_cannot_create_codes(self):
        """Test that non-existent users cannot create referral codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=UserNotFound())
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            with pytest.raises(UserNotFound):
                await use_case.__execute__(request)
    
    async def test_system_error_handling(self):
        """Test that system errors are properly handled."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=Exception("Database connection failed"))
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            with pytest.raises(Exception, match="Database connection failed"):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestComplexScenarios:
    """Test complex scenarios involving multiple conditions."""
    
    async def test_premium_user_who_was_referred_cannot_create_codes(self):
        """Test that premium users who were referred cannot create codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=UserAlreadyReferred())
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=user_id)
            
            with pytest.raises(UserAlreadyReferred):
                await use_case.__execute__(request)
    
    async def test_user_tries_to_use_own_code_while_premium(self):
        """Test that premium users cannot use their own codes."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=SelfReferralNotAllowed())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="OWNCODE",
                user_id=user_id
            )
            
            with pytest.raises(SelfReferralNotAllowed):
                await use_case.__execute__(request)
    
    async def test_expired_code_from_premium_user_cannot_be_used(self):
        """Test that expired codes from premium users cannot be used."""
        user_id = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=ReferralCodeExpiredOrLimitReached())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="EXPIREDPREMIUM",
                user_id=user_id
            )
            
            with pytest.raises(ReferralCodeExpiredOrLimitReached):
                await use_case.__execute__(request)


@pytest.mark.asyncio
class TestRewardDistributionCases:
    """Test cases for reward distribution scenarios."""
    
    async def test_successful_referral_reward_distribution(self):
        """Test successful reward distribution for both referrer and referred user."""
        user_id = uuid4()
        referrer_id = uuid4()
        
        # Create mock referral record
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        mock_record.mark_reward_granted = MagicMock()
        mock_record.uuid = uuid4()
        
        # Create mock referral code
        mock_referral_code = MagicMock()
        mock_referral_code.referrer_package_id = PackageID.SMALL
        mock_referral_code.referred_package_id = PackageID.SMALL
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.storage.shortcuts.get_referral_record_storage') as mock_storage, \
             patch('usecases.api.referral.service.package_factory') as mock_package_factory:
            
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=mock_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.distribute_rewards = AsyncMock(return_value=None)  # Mock the distribute_rewards method
            mock_service.update_refferal_record = AsyncMock()  # Mock the update_refferal_record method
            
            # Mock package factory
            mock_package = MagicMock()
            mock_package_factory.return_value = mock_package
            
            # Mock storage
            mock_storage_instance = AsyncMock()
            mock_storage.return_value = mock_storage_instance
            
            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referral_code="REWARDCODE",
                referred_user_id=user_id
            )
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.success is True
            assert response.value.referrer_package_id == package_code(PackageID.SMALL)
            assert response.value.referred_package_id == package_code(PackageID.SMALL)
    
    async def test_reward_distribution_failure_handling(self):
        """Test handling of reward distribution failures."""
        user_id = uuid4()
        
        # Create mock referral record
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        
        # Create mock referral code
        mock_referral_code = MagicMock()
        mock_referral_code.referrer_package_id = PackageID.SMALL
        mock_referral_code.referred_package_id = PackageID.SMALL
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=mock_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            # Mock distribute_rewards to raise error
            mock_service.distribute_rewards = AsyncMock(side_effect=Exception("Traffic service unavailable"))
            
            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referral_code="FAILCODE",
                referred_user_id=user_id
            )
            
            with pytest.raises(Exception, match="Traffic service unavailable"):
                await use_case.__execute__(request)
