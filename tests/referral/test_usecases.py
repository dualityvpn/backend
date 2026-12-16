"""Test suite for referral use cases."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from duality_config.catalog import InstalledConfig

from settings import Settings

from model.referral.referral import (
    ReferralCode, ReferralRecord, ReferralStatus, 
    ReferralCodeState, CodeType
)
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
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
    MaxActiveCodesExceeded,
    InvalidReferralCode,
    UserNotFound
)


@pytest.mark.asyncio
class TestCreateReferralCodeUseCase:
    """Test cases for CreateReferralCodeUseCase."""
    
    async def test_create_referral_code_success(self, test_user_id, sample_user_referral_code):
        """Test successful referral code creation."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.get_active_codes_count = AsyncMock(return_value=1)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=test_user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.referral_code == "TESTREF1"
            assert response.value.max_uses == 1
            assert response.value.current_uses == 0
            assert response.value.state == "active"
            assert response.value.active_codes_count == 1
            assert response.value.can_create_more is True
    
    async def test_create_referral_code_at_limit(self, test_user_id, sample_user_referral_code):
        """Test referral code creation when at limit."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.get_active_codes_count = AsyncMock(return_value=10)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=test_user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.can_create_more is False
    
    async def test_create_referral_code_service_error(self, test_user_id):
        """Test referral code creation with service error."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_referral_code = AsyncMock(side_effect=MaxActiveCodesExceeded(10, 10))

            use_case = CreateReferralCodeUseCase()
            request = CreateReferralCodeRequest(user_id=test_user_id)

            with pytest.raises(MaxActiveCodesExceeded):
                await use_case.__execute__(request)
@pytest.mark.asyncio
class TestValidateReferralCodeUseCase:
    """Test cases for ValidateReferralCodeUseCase."""
    
    async def test_validate_referral_code_valid(self, test_user_id):
        """Test successful validation of referral code."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=MagicMock())

            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="TESTREF1",
                user_id=test_user_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.is_valid is True

    async def test_validate_referral_code_invalid(self, test_user_id):
        """Test validation of invalid referral code."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=InvalidReferralCode())
            
            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referral_code="INVALID",
                user_id=test_user_id
            )
            
            with pytest.raises(InvalidReferralCode):
                await use_case.__execute__(request)

    async def test_validate_referral_code_with_referrer_user_id(self, test_user_id):
        """Test successful validation using referrer_user_id."""
        referrer_id = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=MagicMock())

            use_case = ValidateReferralCodeUseCase()
            request = ValidateReferralCodeRequest(
                referrer_user_id=referrer_id,
                user_id=test_user_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.is_valid is True
            # Verify service was called with referrer_user_id
            mock_service.validate_referral_code.assert_called_once_with(
                code=None,
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id,
                auto_create_code=False
            )


@pytest.mark.asyncio
class TestGetActiveCodesUseCase:
    """Test cases for GetActiveCodesUseCase."""
    
    async def test_get_active_codes_success(self, test_user_id, sample_user_referral_code):
        """Test getting active referral codes."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.cleanup_expired_codes = AsyncMock()
            mock_service.get_user_active_codes = AsyncMock(return_value=[sample_user_referral_code])
            mock_service.rewards_config.max_active_codes_per_user = 10
            mock_service.count_earned_rewards = AsyncMock(return_value=2)
            
            use_case = GetActiveCodesUseCase()
            request = GetActiveCodesRequest(user_id=test_user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert len(response.value.active_codes) == 1
            assert response.value.count == 1
            assert response.value.max_allowed == 10
            
            code_info = response.value.active_codes[0]
            assert code_info.code == "TESTREF1"
            assert code_info.state == "active"
            assert code_info.share_url == f"{str(Settings.TELEGRAM_SITE_URL).rstrip('/')}/r/TESTREF1"

            premium = InstalledConfig.referral().premium
            assert response.value.premium.model_dump() == {
                "referred_premium_days": premium.referred_premium_days,
                "referrer_premium_days": premium.referrer_premium_days,
                "referrer_rewards_per_year": premium.referrer_rewards_per_year,
                "referrer_rewards_left": premium.referrer_rewards_per_year - 2,
            }
    
    async def test_get_active_codes_empty(self, test_user_id):
        """Test getting active codes when user has none."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.cleanup_expired_codes = AsyncMock()
            mock_service.get_user_active_codes = AsyncMock(return_value=[])
            mock_service.rewards_config.max_active_codes_per_user = 10
            mock_service.count_earned_rewards = AsyncMock(return_value=0)
            
            use_case = GetActiveCodesUseCase()
            request = GetActiveCodesRequest(user_id=test_user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert len(response.value.active_codes) == 0
            assert response.value.count == 0


@pytest.mark.asyncio
class TestGetAllCodesUseCase:
    """Test cases for GetAllCodesUseCase."""
    
    async def test_get_all_codes_success(self, test_user_id, sample_user_referral_code, sample_completed_referral_code):
        """Test getting all referral codes."""
        all_codes = [sample_user_referral_code, sample_completed_referral_code]
        active_codes = [sample_user_referral_code]
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.cleanup_expired_codes = AsyncMock()
            mock_service.get_user_all_codes = AsyncMock(return_value=all_codes)
            mock_service.get_user_active_codes = AsyncMock(return_value=active_codes)
            mock_service.rewards_config.max_active_codes_per_user = 10
            
            use_case = GetAllCodesUseCase()
            request = GetAllCodesRequest(user_id=test_user_id)
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert len(response.value.all_codes) == 2
            assert response.value.active_count == 1
            assert response.value.total_count == 2


@pytest.mark.asyncio
class TestProcessReferralUseCase:
    """Test cases for ProcessReferralUseCase."""
    
    async def test_process_referral_success(self, test_user_id, referrer_user_id, sample_user_referral_code):
        """Test successful referral processing."""
        # Create mock referral record
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        mock_record.mark_reward_granted = MagicMock()
        mock_record.uuid = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.storage.shortcuts.get_referral_record_storage') as mock_storage, \
             patch('usecases.api.referral.service.package_factory') as mock_package_factory:
            
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()  # Mock the update_refferal_record method
            
            # Mock package factory
            mock_package = MagicMock()
            mock_package_factory.return_value = mock_package
            
            # Mock storage
            mock_storage_instance = AsyncMock()
            mock_storage.return_value = mock_storage_instance
            
            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referral_code="TESTREF1",
                referred_user_id=test_user_id
            )
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.success is True
            assert response.value.referrer_package_id == package_code(PackageID.SMALL)
            assert response.value.referred_package_id == package_code(PackageID.SMALL)
    
    async def test_process_referral_invalid_code(self, test_user_id):
        """Test processing with invalid referral code."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=InvalidReferralCode())
            
            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referral_code="INVALID",
                referred_user_id=test_user_id
            )
            
            with pytest.raises(InvalidReferralCode):
                await use_case.__execute__(request)
    
    async def test_process_referral_distribution_error(self, test_user_id, sample_user_referral_code):
        """Test processing with reward distribution error."""
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:

            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            # Mock reward_code_entry to raise error
            mock_service.reward_code_entry = AsyncMock(side_effect=Exception("Database error"))

            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referral_code="TESTREF1",
                referred_user_id=test_user_id
            )

            with pytest.raises(Exception, match="Database error"):
                await use_case.__execute__(request)

    async def test_process_referral_with_referrer_user_id(self, test_user_id, sample_user_referral_code):
        """Test successful referral processing using referrer_user_id."""
        referrer_id = uuid4()
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        mock_record.mark_reward_granted = MagicMock()
        mock_record.uuid = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.storage.shortcuts.get_referral_record_storage') as mock_storage, \
             patch('usecases.api.referral.service.package_factory') as mock_package_factory:

            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()

            mock_package = MagicMock()
            mock_package_factory.return_value = mock_package

            mock_storage_instance = AsyncMock()
            mock_storage.return_value = mock_storage_instance

            use_case = ProcessReferralUseCase()
            request = ProcessReferralRequest(
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.success is True
            # Verify service was called with referrer_user_id
            mock_service.validate_referral_code.assert_called_once_with(
                code=None,
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id,
                auto_create_code=True
            )

    async def test_process_referral_with_code_and_referrer_applies_both(self, test_user_id, sample_user_referral_code):
        """A link with a promo code and a referrer applies each of them instead of failing with 400."""
        referrer_id = uuid4()
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()

            request = ProcessReferralRequest(
                referral_code="VPN_VR",
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id
            )
            response = await ProcessReferralUseCase().__execute__(request)

            assert response.value.success is True
            calls = mock_service.validate_referral_code.call_args_list
            assert [(c.kwargs["code"], c.kwargs["referrer_user_id"]) for c in calls] == [
                ("VPN_VR", None),
                (None, referrer_id),
            ]

    async def test_process_referral_referrer_applied_when_promo_code_fails(self, test_user_id, sample_user_referral_code):
        """A bad promo code must not cost the user the referrer's reward."""
        referrer_id = uuid4()
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL

        async def validate(code, referrer_user_id, referred_user_id, auto_create_code):
            if code:
                raise InvalidReferralCode()
            return sample_user_referral_code

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=validate)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()

            request = ProcessReferralRequest(
                referral_code="EXPIRED",
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id
            )
            response = await ProcessReferralUseCase().__execute__(request)

            assert response.value.success is True
            mock_service.reward_code_entry.assert_awaited_once()


@pytest.mark.asyncio
class TestApplyReferralCodeUseCase:
    """Test cases for ApplyReferralCodeUseCase."""
    
    async def test_apply_referral_code_success(self, test_user_id, sample_user_account, sample_user_referral_code):
        """Test successful referral code application."""
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        mock_record.mark_reward_granted = MagicMock()
        mock_record.uuid = uuid4()
        
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.api.referral.usecases.get_user_storage') as mock_user_storage, \
             patch('usecases.storage.shortcuts.get_referral_record_storage') as mock_record_storage, \
             patch('usecases.api.referral.service.package_factory') as mock_package_factory:
            
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()  # Mock the update_refferal_record method
            
            # Mock user storage
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=sample_user_account)
            mock_user_storage.return_value = mock_user_storage_instance
            
            # Mock record storage
            mock_record_storage_instance = AsyncMock()
            mock_record_storage.return_value = mock_record_storage_instance
            
            # Mock package factory
            mock_package = MagicMock()
            mock_package_factory.return_value = mock_package
            
            use_case = ApplyReferralCodeUseCase()
            request = ApplyReferralCodeRequest(
                user_id=test_user_id,
                referral_code="TESTREF1"
            )
            
            response = await use_case.__execute__(request)
            
            assert not response.has_errors()
            assert response.value.success is True
            assert response.value.referrer_package_id == package_code(PackageID.SMALL)
            assert response.value.referred_package_id == package_code(PackageID.SMALL)
    
    async def test_apply_referral_code_user_not_found(self, test_user_id):
        """Test applying referral code for non-existent user."""
        with patch('usecases.api.referral.usecases.get_user_storage') as mock_user_storage:
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=None)
            mock_user_storage.return_value = mock_user_storage_instance
            
            use_case = ApplyReferralCodeUseCase()
            request = ApplyReferralCodeRequest(
                user_id=test_user_id,
                referral_code="TESTREF1"
            )
            
            with pytest.raises(UserNotFound):
                await use_case.__execute__(request)
    
    async def test_apply_referral_code_invalid_code(self, test_user_id, sample_user_account):
        """Test applying invalid referral code."""
        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.api.referral.usecases.get_user_storage') as mock_user_storage:
            
            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(side_effect=InvalidReferralCode())
            
            # Mock user storage
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=sample_user_account)
            mock_user_storage.return_value = mock_user_storage_instance
            
            use_case = ApplyReferralCodeUseCase()
            request = ApplyReferralCodeRequest(
                user_id=test_user_id,
                referral_code="INVALID"
            )

            with pytest.raises(InvalidReferralCode):
                await use_case.__execute__(request)

    async def test_apply_referral_code_with_referrer_user_id(self, test_user_id, sample_user_account, sample_user_referral_code):
        """Test successful referral code application using referrer_user_id."""
        referrer_id = uuid4()
        mock_record = MagicMock()
        mock_record.referrer_package_id = PackageID.SMALL
        mock_record.referred_package_id = PackageID.SMALL
        mock_record.mark_reward_granted = MagicMock()
        mock_record.uuid = uuid4()

        with patch('usecases.api.referral.usecases.ReferralService') as mock_service_class, \
             patch('usecases.api.referral.usecases.get_user_storage') as mock_user_storage, \
             patch('usecases.storage.shortcuts.get_referral_record_storage') as mock_record_storage, \
             patch('usecases.api.referral.service.package_factory') as mock_package_factory:

            mock_service = mock_service_class.return_value
            mock_service.validate_referral_code = AsyncMock(return_value=sample_user_referral_code)
            mock_service.process_referral = AsyncMock(return_value=mock_record)
            mock_service.reward_code_entry = AsyncMock(return_value=None)
            mock_service.update_refferal_record = AsyncMock()

            # Mock user storage
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=sample_user_account)
            mock_user_storage.return_value = mock_user_storage_instance

            # Mock record storage
            mock_record_storage_instance = AsyncMock()
            mock_record_storage.return_value = mock_record_storage_instance

            # Mock package factory
            mock_package = MagicMock()
            mock_package_factory.return_value = mock_package

            use_case = ApplyReferralCodeUseCase()
            request = ApplyReferralCodeRequest(
                user_id=test_user_id,
                referrer_user_id=referrer_id
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()
            assert response.value.success is True
            # Verify service was called with referrer_user_id
            mock_service.validate_referral_code.assert_called_once_with(
                code=None,
                referrer_user_id=referrer_id,
                referred_user_id=test_user_id,
                auto_create_code=True
            )
