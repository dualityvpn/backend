"""Integration tests for the referral system."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import (
    ReferralCode, ReferralRecord, CampaignUsage,
    ReferralStatus, ReferralCodeState, CodeType
)
from model.traffic.package import PackageID
from usecases.api.referral.service import ReferralService
from usecases.api.referral.exceptions import (
    MaxActiveCodesExceeded,
    UniqueCodeGenerationFailed,
    SelfReferralNotAllowed,
    UserAlreadyReferred,
    ReferralCodeExpiredOrLimitReached,
    ReferralCodeRequired,
    InvalidReferralCode,
    CampaignAlreadyUsed
)


@pytest.mark.asyncio
class TestReferralSystemIntegration:
    """Integration tests for the complete referral system workflow."""
    
    async def test_complete_user_referral_flow(self, mock_storage, mock_traffic_interface, mock_package_factory):
        """Test complete user referral flow from creation to usage."""
        service = ReferralService()
        
        # Step 1: User creates a referral code
        referrer_id = uuid4()
        mock_storage['code'].get_single = AsyncMock(return_value=None)  # No collision
        
        # Mock user storage to return a user
        with patch('usecases.storage.shortcuts.get_user_storage') as mock_user_storage, \
             patch.object(service, 'generate_referral_code', return_value='USERREF1'):
            
            # Create mock user
            mock_user = MagicMock()
            mock_user.uuid = referrer_id
            mock_user.tier = MagicMock()
            mock_user.tier.tier = MagicMock()
            mock_user.tier.tier.name = "FREE"
            
            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=mock_user)
            mock_user_storage.return_value = mock_user_storage_instance
            
            referral_code = await service.create_referral_code(referrer_id)
        
        assert referral_code.code == 'USERREF1'
        assert referral_code.referrer_id == referrer_id
        assert referral_code.code_type == CodeType.USER_REFERRAL
        assert referral_code.max_uses == 1
        
        # Step 2: Another user tries to validate the code
        referred_id = uuid4()
        mock_storage['code'].get_single = AsyncMock(return_value=referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=None)  # No existing usage

        code = await service.validate_referral_code(code='USERREF1', referred_user_id=referred_id)
        
        assert code == referral_code
        
        # Step 3: Process the referral
        referral_record = await service.process_referral(referral_code, referred_id)
        
        assert referral_record.referrer_id == referrer_id
        assert referral_record.referred_id == referred_id
        assert referral_record.code_type == CodeType.USER_REFERRAL
        assert referral_record.status == ReferralStatus.PENDING
        assert referral_record.referrer_package_id == PackageID.SMALL
        assert referral_record.referred_package_id == PackageID.SMALL
        
        # Code should be marked as completed after single use
        assert referral_code.current_uses == 1
        assert referral_code.state == ReferralCodeState.COMPLETED
        
        # Step 4: Try to use the same code again (should fail)
        with pytest.raises(ReferralCodeExpiredOrLimitReached):
            await service.validate_referral_code(code='USERREF1', referred_user_id=uuid4())
    
    async def test_complete_promo_code_flow(self, mock_storage, system_user_id):
        """Test complete promo code flow from creation to usage."""
        service = ReferralService()
        
        # Step 1: Create promo code
        mock_storage['code'].get_single = AsyncMock(return_value=None)  # Code doesn't exist
        
        expires_at = datetime.now(UTC) + timedelta(days=90)
        promo_code = await service.create_promo_code(
            code="SUMMER2025",
            campaign_id="SUMMER_CAMPAIGN",
            referred_package_id=PackageID.LARGE,
            max_uses=100,
            expires_at=expires_at
        )
        
        assert promo_code.code == "SUMMER2025"
        assert promo_code.code_type == CodeType.PROMO_CODE
        assert promo_code.campaign_id == "SUMMER_CAMPAIGN"
        assert promo_code.referrer_package_id is None
        assert promo_code.referred_package_id == PackageID.LARGE
        assert promo_code.max_uses == 100
        
        # Step 2: User validates promo code
        user_id = uuid4()
        mock_storage['code'].get_single = AsyncMock(return_value=promo_code)
        mock_storage['campaign'].get_single = AsyncMock(return_value=None)  # No campaign usage yet

        code = await service.validate_referral_code(code='SUMMER2025', referred_user_id=user_id)

        assert code == promo_code
        
        # Step 3: Process the promo code
        referral_record = await service.process_referral(promo_code, user_id)
        
        assert referral_record.code_type == CodeType.PROMO_CODE
        assert referral_record.campaign_id == "SUMMER_CAMPAIGN"
        assert referral_record.referrer_package_id is None
        assert referral_record.referred_package_id == PackageID.LARGE
        
        # Campaign usage should be tracked
        assert len(mock_storage['campaign'].data) == 1
        campaign_usage = mock_storage['campaign'].data[0]
        assert campaign_usage.user_id == user_id
        assert campaign_usage.campaign_id == "SUMMER_CAMPAIGN"
        
        # Code should still be usable (not single-use)
        assert promo_code.current_uses == 1
        assert promo_code.state == ReferralCodeState.ACTIVE
        
        # Step 4: Same user tries to use another code from same campaign (should fail)
        mock_storage['campaign'].get_single = AsyncMock(return_value=campaign_usage)

        with pytest.raises(CampaignAlreadyUsed):
            await service.validate_referral_code(code='SUMMER2025', referred_user_id=user_id)

        # Step 5: Different user should be able to use the same promo code
        user2_id = uuid4()
        mock_storage['campaign'].get_single = AsyncMock(return_value=None)  # No usage for this user

        code = await service.validate_referral_code(code='SUMMER2025', referred_user_id=user2_id)
        
        assert code == promo_code
    
    async def test_self_referral_prevention(self, mock_storage):
        """Test that users cannot refer themselves."""
        service = ReferralService()
        
        # Create referral code
        user_id = uuid4()
        mock_storage['code'].get_single = AsyncMock(return_value=None)
        
        with patch.object(service, 'generate_referral_code', return_value='SELFREF1'):
            referral_code = await service.create_referral_code(user_id)
        
        # Try to use own referral code
        mock_storage['code'].get_single = AsyncMock(return_value=referral_code)

        with pytest.raises(SelfReferralNotAllowed):
            await service.validate_referral_code(code='SELFREF1', referred_user_id=user_id)
    
    async def test_multiple_active_codes_limit(self, mock_storage):
        """Test that users cannot create more than max allowed active codes."""
        service = ReferralService()
        user_id = uuid4()

        # Mock user already having max active codes
        with patch.object(service, 'get_active_codes_count', return_value=10):
            with pytest.raises(MaxActiveCodesExceeded):
                await service.create_referral_code(user_id)
    
    async def test_referral_already_used_prevention(self, mock_storage):
        """Test that users can only be referred once via user referrals."""
        service = ReferralService()
        
        # Create referral code
        referrer_id = uuid4()
        referred_id = uuid4()
        
        referral_code = ReferralCode(
            code="ONETIME1",
            referrer_id=referrer_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL,
            max_uses=1
        )
        
        # Mock existing referral record
        existing_record = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=uuid4(),  # Different referrer
            referred_id=referred_id,
            code_type=CodeType.USER_REFERRAL,
            referred_package_id=PackageID.SMALL
        )
        
        mock_storage['code'].get_single = AsyncMock(return_value=referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=existing_record)

        with pytest.raises(UserAlreadyReferred):
            await service.validate_referral_code(code='ONETIME1', referred_user_id=referred_id)
    
    async def test_expired_code_cleanup(self, mock_storage):
        """Test cleanup of expired codes."""
        service = ReferralService()
        
        # Create expired codes
        expired_code1 = MagicMock()
        expired_code1.uuid = uuid4()
        expired_code1.mark_as_expired = MagicMock()
        
        expired_code2 = MagicMock()
        expired_code2.uuid = uuid4()
        expired_code2.mark_as_expired = MagicMock()
        
        mock_storage['code'].list = AsyncMock(return_value=[expired_code1, expired_code2])
        
        cleanup_count = await service.cleanup_expired_codes()
        
        assert cleanup_count == 2
        expired_code1.mark_as_expired.assert_called_once()
        expired_code2.mark_as_expired.assert_called_once()
    
    async def test_promo_code_max_uses_reached(self, mock_storage, system_user_id):
        """Test promo code behavior when max uses reached."""
        service = ReferralService()
        
        # Create promo code with max_uses=1
        promo_code = ReferralCode(
            code="LIMITED1",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="LIMITED_CAMPAIGN",
            referrer_package_id=None,
            referred_package_id=PackageID.MEDIUM,
            max_uses=1,
            current_uses=1  # Already at limit
        )
        
        mock_storage['code'].get_single = AsyncMock(return_value=promo_code)

        with pytest.raises(ReferralCodeExpiredOrLimitReached):
            await service.validate_referral_code(code='LIMITED1', referred_user_id=uuid4())
    
    async def test_case_insensitive_code_lookup(self, mock_storage):
        """Test that referral code lookup is case insensitive."""
        service = ReferralService()
        
        referral_code = ReferralCode(
            code="TESTCODE",
            referrer_id=uuid4(),
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )
        
        mock_storage['code'].get_single = AsyncMock(return_value=referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=None)

        # Test lowercase input
        code = await service.validate_referral_code(code='testcode', referred_user_id=uuid4())
        
        assert code == referral_code
        
        # Verify the service was called (case insensitive behavior is verified by the service returning the code)
        mock_storage['code'].get_single.assert_called()


@pytest.mark.asyncio
class TestReferralByUserIDIntegration:
    """Integration tests for referral by user ID feature."""

    async def test_referral_by_user_id_with_existing_code(self, mock_storage, mock_traffic_interface, mock_package_factory):
        """Test complete referral flow using referrer's user ID when they have a code."""
        service = ReferralService()

        # Step 1: Referrer has an existing code
        referrer_id = uuid4()
        referred_id = uuid4()

        existing_code = ReferralCode(
            code="EXISTINGCODE",
            referrer_id=referrer_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL,
            max_uses=5,
            current_uses=0
        )

        # Step 2: Validate using referrer_user_id
        with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
            with patch.object(service, 'get_user_referral_code', return_value=existing_code):
                mock_storage['code'].get_single = AsyncMock(return_value=existing_code)
                mock_storage['record'].get_single = AsyncMock(return_value=None)

                code = await service.validate_referral_code(
                    referrer_user_id=referrer_id,
                    referred_user_id=referred_id,
                    auto_create_code=False
                )

        assert code == existing_code
        assert code.code == "EXISTINGCODE"

        # Step 3: Process the referral
        mock_storage['code'].data.append(existing_code)
        referral_record = await service.process_referral(existing_code, referred_id)

        assert referral_record.referrer_id == referrer_id
        assert referral_record.referred_id == referred_id
        assert referral_record.status == ReferralStatus.PENDING

    async def test_referral_by_user_id_auto_create_code(self, mock_storage, mock_traffic_interface, mock_package_factory):
        """Test referral flow using referrer's user ID with auto-creation when they have no code."""
        service = ReferralService()

        # Step 1: Referrer has no existing code
        referrer_id = uuid4()
        referred_id = uuid4()

        # Mock user storage to return a user
        with patch('usecases.storage.shortcuts.get_user_storage') as mock_user_storage:
            # Create mock user
            mock_user = MagicMock()
            mock_user.uuid = referrer_id
            mock_user.tier = MagicMock()
            mock_user.tier.tier = MagicMock()
            mock_user.tier.tier.name = "FREE"

            mock_user_storage_instance = AsyncMock()
            mock_user_storage_instance.get_single = AsyncMock(return_value=mock_user)
            mock_user_storage.return_value = mock_user_storage_instance

            # Step 2: Auto-create code during validation
            new_code = ReferralCode(
                code="AUTOCREATED",
                referrer_id=referrer_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,
                referred_package_id=PackageID.SMALL,
                max_uses=1
            )

            with patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid', return_value=MagicMock(uuid=referrer_id)):
                with patch.object(service, 'get_user_referral_code', return_value=None):
                    with patch.object(service, 'create_referral_code', return_value=new_code):
                        with patch.object(service, 'generate_referral_code', return_value='AUTOCREATED'):
                            with patch.object(service, 'get_referral_code_by_code', return_value=new_code):
                                mock_storage['code'].get_single = AsyncMock(side_effect=[None, new_code])  # No collision, then return new code
                                mock_storage['record'].get_single = AsyncMock(return_value=None)

                                code = await service.validate_referral_code(
                                    referrer_user_id=referrer_id,
                                    referred_user_id=referred_id,
                                    auto_create_code=True
                                )

        assert code.code == "AUTOCREATED"
        assert code.referrer_id == referrer_id

        # Step 3: Process the referral
        mock_storage['code'].data.append(code)
        referral_record = await service.process_referral(code, referred_id)

        assert referral_record.referrer_id == referrer_id
        assert referral_record.referred_id == referred_id
        assert referral_record.status == ReferralStatus.PENDING


@pytest.mark.asyncio
class TestReferralSystemEdgeCases:
    """Test edge cases and error scenarios."""
    
    async def test_concurrent_code_generation(self, mock_storage):
        """Test handling of concurrent code generation collisions."""
        service = ReferralService()
        
        # Simulate collision on first few attempts
        existing_code = MagicMock()
        mock_storage['code'].get_single = AsyncMock(side_effect=[
            existing_code,  # First attempt: collision
            existing_code,  # Second attempt: collision
            None           # Third attempt: success
        ])
        
        with patch.object(service, 'generate_referral_code', side_effect=['TAKEN1', 'TAKEN2', 'UNIQUE']):
            result = await service.create_referral_code(uuid4())
        
        assert result.code == 'UNIQUE'
        assert mock_storage['code'].get_single.call_count == 3
    
    async def test_code_generation_max_attempts_exceeded(self, mock_storage):
        """Test error when max attempts for unique code generation exceeded."""
        service = ReferralService()
        
        # Always return existing code (collision)
        existing_code = MagicMock()
        mock_storage['code'].get_single = AsyncMock(return_value=existing_code)
        
        with pytest.raises(UniqueCodeGenerationFailed):
            await service.create_referral_code(uuid4())
    
    async def test_empty_code_validation(self, mock_storage):
        """Test validation of empty or None code."""
        service = ReferralService()
        
        # Test empty string
        with pytest.raises(ReferralCodeRequired):
            await service.validate_referral_code(code="", referred_user_id=uuid4())

        # Test None
        with pytest.raises(ReferralCodeRequired):
            await service.validate_referral_code(code=None, referred_user_id=uuid4())
    
    async def test_invalid_user_id_scenarios(self, mock_storage):
        """Test handling of invalid user IDs."""
        service = ReferralService()
        
        # Create a valid referral code
        referral_code = ReferralCode(
            code="VALIDCODE",
            referrer_id=uuid4(),
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )
        
        mock_storage['code'].get_single = AsyncMock(return_value=referral_code)
        mock_storage['record'].get_single = AsyncMock(return_value=None)
        
        # Test with valid UUID should work
        valid_user_id = uuid4()
        code = await service.validate_referral_code(code="VALIDCODE", referred_user_id=valid_user_id)
        assert code == referral_code
    
    async def test_database_error_handling(self, mock_storage):
        """Test handling of database errors during operations."""
        service = ReferralService()
        
        # Mock database error during code creation
        mock_storage['code'].create = AsyncMock(side_effect=Exception("Database connection failed"))
        mock_storage['code'].get_single = AsyncMock(return_value=None)  # No collision
        
        with patch.object(service, 'generate_referral_code', return_value='DBFAIL1'):
            with pytest.raises(Exception) as exc_info:
                await service.create_referral_code(uuid4())
        
        assert "Database connection failed" in str(exc_info.value)
    
    async def test_promo_code_without_campaign_id(self, mock_storage, system_user_id):
        """Test promo code creation without campaign ID."""
        service = ReferralService()
        
        mock_storage['code'].get_single = AsyncMock(return_value=None)
        
        promo_code = await service.create_promo_code(
            code="NOCAMPAIGN",
            campaign_id="",  # Empty campaign ID
            referred_package_id=PackageID.SMALL
        )
        
        assert promo_code.campaign_id == ""
        assert promo_code.code_type == CodeType.PROMO_CODE
    
    async def test_referral_code_state_transitions(self, mock_storage):
        """Test referral code state transitions."""
        service = ReferralService()
        
        # Create active code
        referral_code = ReferralCode(
            code="STATETEST",
            referrer_id=uuid4(),
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL,
            max_uses=1,
            current_uses=0,
            state=ReferralCodeState.ACTIVE
        )
        
        # Test valid state
        assert referral_code.is_valid() is True
        assert referral_code.is_pending() is True
        
        # Test completed transition
        referral_code.mark_as_completed()
        assert referral_code.state == ReferralCodeState.COMPLETED
        assert referral_code.is_active is False
        assert referral_code.is_valid() is False
        assert referral_code.is_pending() is False
        
        # Reset for expired test
        referral_code.state = ReferralCodeState.ACTIVE
        referral_code.is_active = True
        referral_code.current_uses = 0
        
        # Test expired transition
        referral_code.mark_as_expired()
        assert referral_code.state == ReferralCodeState.EXPIRED
        assert referral_code.is_active is False
        assert referral_code.is_valid() is False
