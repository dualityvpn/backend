"""Test suite for ReferralService."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import (
    ReferralCode, ReferralRecord, CampaignUsage, ReferralStatus, 
    ReferralCodeState, CodeType, ReferralRewards
)
from model.traffic.package import PackageID
from usecases.api.referral.service import ReferralService
from usecases.api.referral.exceptions import (
    MaxActiveCodesExceeded,
    UniqueCodeGenerationFailed,
    PromoCodeAlreadyExists,
    PromoCodeHasVoucherForm,
    ReferralCodeRequired,
    InvalidReferralCode,
    SelfReferralNotAllowed,
    ReferralCodeExpiredOrLimitReached,
    UserAlreadyReferred,
    CampaignAlreadyUsed,
    NoActiveReferralCode,
    ReferrerUserNotFound
)


class TestReferralServiceCodeGeneration:
    """Test cases for referral code generation functionality."""
    
    def test_generate_referral_code_default_length(self):
        """Test generating referral code with default length."""
        service = ReferralService()
        code = service.generate_referral_code()
        
        assert len(code) == 8
        assert code.isalnum()
        assert code.isupper()
        # Verify no confusing characters
        assert '0' not in code
        assert 'O' not in code
        assert 'I' not in code
        assert '1' not in code
    
    def test_generate_referral_code_custom_length(self):
        """Test generating referral code with custom length."""
        service = ReferralService()
        code = service.generate_referral_code(length=12)
        
        assert len(code) == 12
        assert code.isalnum()
        assert code.isupper()
    
    def test_generate_referral_code_uniqueness(self):
        """Test that generated codes are unique."""
        service = ReferralService()
        codes = [service.generate_referral_code() for _ in range(100)]
        
        # All codes should be unique
        assert len(set(codes)) == 100


@pytest.mark.asyncio
class TestReferralServiceCreate:
    """Test cases for creating referral codes."""
    
    async def test_create_referral_code_success(self, mock_storage, test_user_id):
        """Test successful creation of referral code."""
        service = ReferralService()
        
        # Mock that no code exists with the generated code
        mock_storage['code'].get_single = AsyncMock(return_value=None)
        
        with patch.object(service, 'generate_referral_code', return_value='TESTCODE'), \
             patch('usecases.api.referral.service.get_user_storage') as mock_user_storage:
            # Mock user with non-subscription tier
            mock_user = MagicMock()
            mock_user.tier = MagicMock()
            mock_user.tier.tier = MagicMock()
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=mock_user)
            mock_user_storage.return_value = mock_user_storage_instance

            result = await service.create_referral_code(test_user_id)
        
        assert result.code == 'TESTCODE'
        assert result.referrer_id == test_user_id
        assert result.code_type == CodeType.USER_REFERRAL
        assert result.max_uses == 1
        assert result.state == ReferralCodeState.ACTIVE
        assert result.is_active is True
    
    async def test_create_referral_code_too_many_active(self, mock_storage, test_user_id):
        """Test creating referral code when user has too many active codes."""
        service = ReferralService()

        # Mock 10 active codes (at limit)
        with patch.object(service, 'get_active_codes_count', return_value=10), \
             patch('usecases.api.referral.service.get_user_storage') as mock_user_storage:
            mock_user = MagicMock()
            mock_user.tier = MagicMock()
            mock_user.tier.tier = MagicMock()
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=mock_user)
            mock_user_storage.return_value = mock_user_storage_instance

            with pytest.raises(MaxActiveCodesExceeded) as exc_info:
                await service.create_referral_code(test_user_id)
        
        assert "already has 10 active referral codes" in str(exc_info.value.message)
    
    async def test_create_referral_code_collision_retry(self, mock_storage, test_user_id):
        """Test handling code collision and retry."""
        service = ReferralService()
        
        # Get the actual storage instance and mock collision on first attempt, success on second
        from usecases.storage.shortcuts import get_referral_code_storage
        actual_storage = get_referral_code_storage()
        existing_code = MagicMock()
        actual_storage.get_single = AsyncMock(side_effect=[existing_code, None])
        
        with patch.object(service, 'generate_referral_code', side_effect=['TAKEN', 'UNIQUE']), \
             patch('usecases.api.referral.service.get_user_storage') as mock_user_storage:
            mock_user = MagicMock()
            mock_user.tier = MagicMock()
            mock_user.tier.tier = MagicMock()
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=mock_user)
            mock_user_storage.return_value = mock_user_storage_instance

            result = await service.create_referral_code(test_user_id)
        
        assert result.code == 'UNIQUE'
    
    async def test_create_promo_code_success(self, mock_storage, system_user_id):
        """Test successful creation of promo code."""
        service = ReferralService()
        
        # Mock that code doesn't exist
        mock_storage['code'].get_single = AsyncMock(return_value=None)
        
        expires_at = datetime.now(UTC) + timedelta(days=90)
        result = await service.create_promo_code(
            code="PROMO100",
            campaign_id="VPN_BOOST_2025",
            referred_package_id=PackageID.LARGE,
            max_uses=1000,
            expires_at=expires_at
        )
        
        assert result.code == "PROMO100"
        assert result.referrer_id == system_user_id
        assert result.code_type == CodeType.PROMO_CODE
        assert result.campaign_id == "VPN_BOOST_2025"
        assert result.referrer_package_id is None
        assert result.referred_package_id == PackageID.LARGE
        assert result.max_uses == 1000
        assert result.expires_at == expires_at
    
    async def test_create_promo_code_already_exists(self, mock_storage):
        """Test creating promo code that already exists."""
        service = ReferralService()
        
        # Get the actual storage instance and mock existing code
        from usecases.storage.shortcuts import get_referral_code_storage
        actual_storage = get_referral_code_storage()
        existing_code = MagicMock()
        actual_storage.get_single = AsyncMock(return_value=existing_code)
        
        with pytest.raises(PromoCodeAlreadyExists) as exc_info:
            await service.create_promo_code(
                code="EXISTING",
                campaign_id="TEST",
                referred_package_id=PackageID.SMALL
            )
        
        assert "already exists" in str(exc_info.value.message)

    @pytest.mark.parametrize("code", ["ABCD-EFGH-JKLM-NPQR", "abcdefghjklmnpqr"])
    async def test_a_promo_code_in_the_form_of_a_voucher_key_is_refused(self, mock_storage, code):
        """The one code field redeems that form as a voucher key, so no promo code has it."""
        from usecases.storage.shortcuts import get_referral_code_storage
        storage = get_referral_code_storage()
        storage.get_single = AsyncMock(return_value=None)
        storage.save = AsyncMock()

        with pytest.raises(PromoCodeHasVoucherForm):
            await ReferralService().create_promo_code(code=code, campaign_id="TEST", referred_package_id=PackageID.SMALL)

        storage.save.assert_not_awaited()


@pytest.mark.asyncio
class TestReferralServiceValidation:
    """Test cases for referral code validation."""
    
    async def test_validate_referral_code_valid_user_referral(self, mock_storage, sample_user_referral_code, test_user_id):
        """Test validating a valid user referral code."""
        service = ReferralService()
        
        # Mock finding the code
        mock_storage['code'].get_single = AsyncMock(return_value=sample_user_referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=None)  # No existing record

        result = await service.validate_referral_code(code="TESTREF1", referred_user_id=test_user_id)

        assert result == sample_user_referral_code

    async def test_validate_referral_code_empty_code(self, mock_storage, test_user_id):
        """Test validating empty referral code."""
        service = ReferralService()

        with pytest.raises(ReferralCodeRequired):
            await service.validate_referral_code(code="", referred_user_id=test_user_id)

    async def test_validate_referral_code_not_found(self, mock_storage, test_user_id):
        """Test validating non-existent referral code."""
        service = ReferralService()

        mock_storage['code'].get_single = AsyncMock(return_value=None)

        with pytest.raises(InvalidReferralCode):
            await service.validate_referral_code(code="NOTFOUND", referred_user_id=test_user_id)

    async def test_validate_referral_code_self_referral(self, mock_storage, sample_user_referral_code, referrer_user_id):
        """Test validating referral code for self-referral."""
        service = ReferralService()

        mock_storage['code'].get_single = AsyncMock(return_value=sample_user_referral_code)

        with pytest.raises(SelfReferralNotAllowed):
            await service.validate_referral_code(code="TESTREF1", referred_user_id=referrer_user_id)

    async def test_validate_referral_code_already_referred(self, mock_storage, sample_user_referral_code, test_user_id):
        """Test validating referral code when user already referred."""
        service = ReferralService()

        # Mock existing referral record
        existing_record = MagicMock()
        mock_storage['code'].get_single = AsyncMock(return_value=sample_user_referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=existing_record)

        with pytest.raises(UserAlreadyReferred):
            await service.validate_referral_code(code="TESTREF1", referred_user_id=test_user_id)

    async def test_validate_referral_code_expired(self, mock_storage, sample_expired_referral_code, test_user_id):
        """Test validating expired referral code."""
        service = ReferralService()

        mock_storage['code'].get_single = AsyncMock(return_value=sample_expired_referral_code)

        with pytest.raises(ReferralCodeExpiredOrLimitReached):
            await service.validate_referral_code(code="EXPIRED1", referred_user_id=test_user_id)

    async def test_validate_promo_code_valid(self, mock_storage, sample_promo_code, test_user_id):
        """Test validating a valid promo code."""
        service = ReferralService()

        mock_storage['code'].get_single = AsyncMock(return_value=sample_promo_code)
        mock_storage['campaign'].get_single = AsyncMock(return_value=None)  # No campaign usage

        result = await service.validate_referral_code(code="PROMO100", referred_user_id=test_user_id)

        assert result == sample_promo_code

    async def test_validate_promo_code_campaign_already_used(self, mock_storage, sample_promo_code, test_user_id):
        """Test validating promo code when campaign already used."""
        service = ReferralService()

        # Mock existing campaign usage
        existing_usage = MagicMock()
        mock_storage['code'].get_single = AsyncMock(return_value=sample_promo_code)
        mock_storage['campaign'].get_single = AsyncMock(return_value=existing_usage)

        with pytest.raises(CampaignAlreadyUsed) as exc_info:
            await service.validate_referral_code(code="PROMO100", referred_user_id=test_user_id)

        assert "already used a code from campaign" in str(exc_info.value.message)

    async def test_validate_with_referrer_user_id_has_code(self, mock_storage, test_user_id):
        """Test validation with referrer_user_id when referrer has active code."""
        service = ReferralService()
        referrer_id = uuid4()

        # Mock existing referral code
        existing_code = ReferralCode(
            code="REFERCODE1",
            referrer_id=referrer_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=existing_code):
                mock_storage['code'].get_single = AsyncMock(return_value=existing_code)
                mock_storage['record'].get_single = AsyncMock(return_value=None)

                result = await service.validate_referral_code(
                    referrer_user_id=referrer_id,
                    referred_user_id=test_user_id,
                    auto_create_code=False
                )

        assert result == existing_code

    async def test_validate_with_referrer_user_id_no_code(self, mock_storage, test_user_id):
        """Test validation with referrer_user_id when referrer has no code - should raise."""
        service = ReferralService()
        referrer_id = uuid4()

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=None):
                with pytest.raises(NoActiveReferralCode):
                    await service.validate_referral_code(
                        referrer_user_id=referrer_id,
                        referred_user_id=test_user_id,
                        auto_create_code=False
                    )


@pytest.mark.asyncio
class TestReferralServiceInputValidation:
    """Test cases for validate_referral_input static method."""

    def test_validate_input_code_only(self):
        """Test validation with code only - should pass."""
        # No exception should be raised
        ReferralService.validate_referral_input(code="CODE123")

    def test_validate_input_referrer_user_id_only(self):
        """Test validation with referrer_user_id only - should pass."""
        user_id = uuid4()
        # No exception should be raised
        ReferralService.validate_referral_input(referrer_user_id=user_id)

    def test_validate_input_both_missing(self):
        """Test validation with neither parameter - should raise."""
        with pytest.raises(ReferralCodeRequired):
            ReferralService.validate_referral_input()

    def test_validate_input_both_provided(self):
        """Test validation with both parameters - should raise."""
        from sdk.usecase import ApplicationError
        user_id = uuid4()
        with pytest.raises(ApplicationError) as exc_info:
            ReferralService.validate_referral_input(
                code="CODE123",
                referrer_user_id=user_id
            )
        assert "Cannot provide both" in str(exc_info.value.message)


@pytest.mark.asyncio
class TestReferralServiceCodeResolution:
    """Test cases for resolve_referral_code_string method."""

    async def test_resolve_with_code_string(self):
        """Test resolving when code string is directly provided."""
        service = ReferralService()

        result = await service.resolve_referral_code_string(code="TESTCODE123")

        assert result == "TESTCODE123"

    async def test_resolve_with_referrer_id_has_code(self, mock_storage):
        """Test resolving with referrer_user_id when user has active code."""
        service = ReferralService()
        referrer_id = uuid4()

        # Mock existing referral code
        existing_code = ReferralCode(
            code="USERCODE1",
            referrer_id=referrer_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=existing_code):
                result = await service.resolve_referral_code_string(
                    referrer_user_id=referrer_id,
                    auto_create=False
                )

        assert result == "USERCODE1"

    async def test_resolve_no_code_with_auto_create(self, mock_storage):
        """Test resolving with auto_create when user has no code."""
        service = ReferralService()
        referrer_id = uuid4()

        # Mock no existing code, then created code
        new_code = ReferralCode(
            code="NEWCODE1",
            referrer_id=referrer_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=None):
                with patch.object(service, 'create_referral_code', return_value=new_code):
                    result = await service.resolve_referral_code_string(
                        referrer_user_id=referrer_id,
                        auto_create=True
                    )

        assert result == "NEWCODE1"

    async def test_resolve_no_code_no_auto_create(self, mock_storage):
        """Test resolving without auto_create when user has no code - should raise."""
        service = ReferralService()
        referrer_id = uuid4()

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=None):
                with pytest.raises(NoActiveReferralCode):
                    await service.resolve_referral_code_string(
                        referrer_user_id=referrer_id,
                        auto_create=False
                    )

    async def test_resolve_referrer_not_found(self, mock_storage):
        """Test resolving with non-existent referrer user - should raise."""
        service = ReferralService()
        referrer_id = uuid4()

        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=None):
            with pytest.raises(ReferrerUserNotFound):
                await service.resolve_referral_code_string(
                    referrer_user_id=referrer_id,
                    auto_create=False
                )


@pytest.mark.asyncio
class TestReferralServiceGetOrCreate:
    """Test cases for get_or_create_user_referral_code method."""

    async def test_get_existing_code(self, mock_storage):
        """Test getting existing active code when user has one."""
        service = ReferralService()
        user_id = uuid4()

        # Mock existing code
        existing_code = ReferralCode(
            code="EXISTINGCODE",
            referrer_id=user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch.object(service, 'get_user_referral_code', return_value=existing_code):
            result = await service.get_or_create_user_referral_code(user_id)

        assert result == existing_code
        assert result.code == "EXISTINGCODE"

    async def test_create_when_no_code(self, mock_storage):
        """Test creating new code when user has none."""
        service = ReferralService()
        user_id = uuid4()

        # Mock no existing code
        new_code = ReferralCode(
            code="NEWLYGENERATED",
            referrer_id=user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )

        with patch.object(service, 'get_user_referral_code', return_value=None):
            with patch.object(service, 'create_referral_code', return_value=new_code) as mock_create:
                result = await service.get_or_create_user_referral_code(user_id)

        # Verify create_referral_code was called
        mock_create.assert_called_once_with(user_id)
        assert result == new_code
        assert result.code == "NEWLYGENERATED"


@pytest.mark.asyncio
class TestReferralServiceProcessing:
    """Test cases for processing referrals."""
    
    async def test_process_referral_user_referral(self, mock_storage, sample_user_referral_code, test_user_id):
        """Test processing a user referral."""
        service = ReferralService()
        
        mock_storage['code'].data.append(sample_user_referral_code)

        result = await service.process_referral(sample_user_referral_code, test_user_id)
        
        assert result.referral_code_id == sample_user_referral_code.uuid
        assert result.referrer_id == sample_user_referral_code.referrer_id
        assert result.referred_id == test_user_id
        assert result.code_type == CodeType.USER_REFERRAL
        assert result.status == ReferralStatus.PENDING
        assert result.referrer_package_id == PackageID.SMALL
        assert result.referred_package_id == PackageID.SMALL
        
        # Code should be updated
        assert sample_user_referral_code.current_uses == 1
        assert sample_user_referral_code.state == ReferralCodeState.COMPLETED
    
    async def test_process_referral_promo_code(self, mock_storage, sample_promo_code, test_user_id):
        """Test processing a promo code."""
        service = ReferralService()
        
        mock_storage['code'].data.append(sample_promo_code)

        result = await service.process_referral(sample_promo_code, test_user_id)
        
        assert result.referral_code_id == sample_promo_code.uuid
        assert result.referrer_id == sample_promo_code.referrer_id
        assert result.referred_id == test_user_id
        assert result.code_type == CodeType.PROMO_CODE
        assert result.campaign_id == "VPN_BOOST_2025"
        assert result.referrer_package_id is None
        assert result.referred_package_id == PackageID.LARGE
        
        # Campaign usage should be tracked
        assert len(mock_storage['campaign'].data) == 1
        campaign_usage = mock_storage['campaign'].data[0]
        assert campaign_usage.user_id == test_user_id
        assert campaign_usage.campaign_id == "VPN_BOOST_2025"
        assert campaign_usage.referral_code_used == "PROMO100"


@pytest.mark.asyncio
class TestReferralServiceQueries:
    """Test cases for querying referral data."""
    
    async def test_get_active_codes_count(self, mock_storage, test_user_id):
        """Test getting active codes count."""
        service = ReferralService()
        
        # Mock 3 active codes
        mock_codes = [MagicMock() for _ in range(3)]
        mock_storage['code'].list = AsyncMock(return_value=mock_codes)
        
        count = await service.get_active_codes_count(test_user_id)
        
        assert count == 3
    
    async def test_get_user_active_codes(self, mock_storage, test_user_id):
        """Test getting user's active codes."""
        service = ReferralService()
        
        mock_codes = [MagicMock() for _ in range(2)]
        mock_storage['code'].list = AsyncMock(return_value=mock_codes)
        
        codes = await service.get_user_active_codes(test_user_id)
        
        assert len(codes) == 2
    
    async def test_get_user_all_codes(self, mock_storage, test_user_id):
        """Test getting all user codes."""
        service = ReferralService()
        
        mock_codes = [MagicMock() for _ in range(5)]
        mock_storage['code'].list = AsyncMock(return_value=mock_codes)
        
        codes = await service.get_user_all_codes(test_user_id)
        
        assert len(codes) == 5
    
    async def test_get_referral_code_by_code(self, mock_storage, sample_user_referral_code):
        """Test getting referral code by code string."""
        service = ReferralService()
        
        mock_storage['code'].get_single = AsyncMock(return_value=sample_user_referral_code)
        
        code = await service.get_referral_code_by_code("TESTREF1")
        
        assert code == sample_user_referral_code
    
    async def test_get_referral_code_by_code_case_insensitive(self, mock_storage, sample_user_referral_code):
        """Test getting referral code by code string (case insensitive)."""
        service = ReferralService()
        
        mock_storage['code'].get_single = AsyncMock(return_value=sample_user_referral_code)
        
        code = await service.get_referral_code_by_code("testref1")
        
        assert code == sample_user_referral_code
        # Should query with uppercase
        mock_storage['code'].get_single.assert_called_once()
    
    async def test_get_user_referral_code(self, mock_storage, test_user_id, sample_user_referral_code):
        """Test getting user's first active referral code."""
        service = ReferralService()

        # Mock multiple codes
        first_code = sample_user_referral_code
        second_code = MagicMock()

        mock_storage['code'].list = AsyncMock(return_value=[first_code, second_code])

        code = await service.get_user_referral_code(test_user_id)

        # Should return the first code from the list
        assert code == first_code


@pytest.mark.asyncio
class TestReferralServiceCleanup:
    """Test cases for cleanup functionality."""
    
    async def test_cleanup_expired_codes(self, mock_storage):
        """Test cleaning up expired codes."""
        service = ReferralService()
        
        # Mock expired codes
        expired_code1 = MagicMock()
        expired_code1.uuid = uuid4()
        expired_code1.mark_as_expired = MagicMock()
        
        expired_code2 = MagicMock()
        expired_code2.uuid = uuid4()
        expired_code2.mark_as_expired = MagicMock()
        
        mock_storage['code'].list = AsyncMock(return_value=[expired_code1, expired_code2])
        
        count = await service.cleanup_expired_codes()
        
        assert count == 2
        expired_code1.mark_as_expired.assert_called_once()
        expired_code2.mark_as_expired.assert_called_once()
    
    async def test_cleanup_expired_codes_for_user(self, mock_storage, test_user_id):
        """Test cleaning up expired codes for specific user."""
        service = ReferralService()
        
        mock_storage['code'].list = AsyncMock(return_value=[])
        
        count = await service.cleanup_expired_codes(test_user_id)
        
        assert count == 0
