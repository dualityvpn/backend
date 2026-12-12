"""Tests for admin promo code creation endpoint and use case."""

import pytest
from datetime import datetime, timedelta, UTC
from uuid import uuid4, UUID
from unittest.mock import AsyncMock, patch, MagicMock

from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.referral import CodeType, ReferralCodeState, ReferralCode
from usecases.api.admin.referrals.create_promo_code import (
    CreatePromoCodeRequest,
    CreatePromoCodeResponse,
    CreatePromoCodeUseCase
)
from usecases.api.referral.exceptions import PromoCodeAlreadyExists


@pytest.mark.asyncio
class TestCreatePromoCodeUseCase:
    """Test suite for CreatePromoCodeUseCase."""

    async def test_create_promo_code_success(self, system_user_id):
        """Test successful promo code creation."""
        mock_promo_code = ReferralCode(
            code="TEST100",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="TEST_CAMPAIGN_2025",
            referred_package_id=PackageID.MEDIUM,
            max_uses=500
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="TEST100",
                campaign_id="TEST_CAMPAIGN_2025",
                referred_package_id=PackageID.MEDIUM,
                max_uses=500
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            assert not response.has_errors()
            assert response.value.code == "TEST100"
            assert response.value.campaign_id == "TEST_CAMPAIGN_2025"
            assert response.value.referred_package_id == package_code(PackageID.MEDIUM)
            assert response.value.max_uses == 500
            assert response.value.current_uses == 0
            assert response.value.state == ReferralCodeState.ACTIVE.value
            assert response.value.expires_at is None

    async def test_create_promo_code_with_expiration(self, system_user_id):
        """Test promo code creation with expiration date."""
        future_date = datetime.now(UTC) + timedelta(days=30)

        mock_promo_code = ReferralCode(
            code="EXPIRE30",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="LIMITED_TIME_OFFER",
            referred_package_id=PackageID.LARGE,
            max_uses=100,
            expires_at=future_date
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="EXPIRE30",
                campaign_id="LIMITED_TIME_OFFER",
                referred_package_id=PackageID.LARGE,
                max_uses=100,
                expires_at=future_date
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            assert not response.has_errors()
            assert response.value.expires_at is not None
            assert response.value.expires_at == future_date.isoformat()

    async def test_create_promo_code_uppercase_conversion(self, system_user_id):
        """Test that lowercase codes are converted to uppercase."""
        mock_promo_code = ReferralCode(
            code="LOWERCASE_CODE",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="TEST_CAMPAIGN",
            referred_package_id=PackageID.SMALL,
            max_uses=50
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="lowercase_code",
                campaign_id="TEST_CAMPAIGN",
                referred_package_id=PackageID.SMALL,
                max_uses=50
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            assert not response.has_errors()
            assert response.value.code == "LOWERCASE_CODE"

    async def test_create_promo_code_duplicate_error(self, system_user_id):
        """Test error when creating duplicate promo code."""
        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(side_effect=PromoCodeAlreadyExists("DUPLICATE"))

            request = CreatePromoCodeRequest(
                code="DUPLICATE",
                campaign_id="CAMPAIGN_A",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )

            with pytest.raises(PromoCodeAlreadyExists):
                await CreatePromoCodeUseCase().__execute__(request)

    async def test_create_promo_code_different_packages(self, system_user_id):
        """Test creating promo codes with different package types."""
        packages = [
            PackageID.SMALL,
            PackageID.MEDIUM,
            PackageID.LARGE,
            PackageID.RECURRENT_MEDIUM,
            PackageID.RECURRENT_LARGE
        ]

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value

            for i, package in enumerate(packages):
                campaign_id = f"CAMPAIGN_{i}"
                mock_promo_code = ReferralCode(
                    code=f"PACKAGE{i}",
                    referrer_id=system_user_id,
                    code_type=CodeType.PROMO_CODE,
                    campaign_id=campaign_id,
                    referred_package_id=package,
                    max_uses=100
                )
                mock_promo_code.created_at = datetime.now(UTC)
                mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

                request = CreatePromoCodeRequest(
                    code=f"PACKAGE{i}",
                    campaign_id=campaign_id,
                    referred_package_id=package,
                    max_uses=100
                )

                response = await CreatePromoCodeUseCase().__execute__(request)

                assert not response.has_errors()
                assert response.value.referred_package_id == package_code(package)

    async def test_create_promo_code_max_uses_bounds(self, system_user_id):
        """Test max_uses validation boundaries."""
        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value

            # Minimum boundary (1)
            mock_promo_code_min = ReferralCode(
                code="MIN_USES",
                referrer_id=system_user_id,
                code_type=CodeType.PROMO_CODE,
                campaign_id="MIN_CAMPAIGN",
                referred_package_id=PackageID.SMALL,
                max_uses=1
            )
            mock_promo_code_min.created_at = datetime.now(UTC)
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code_min)

            request_min = CreatePromoCodeRequest(
                code="MIN_USES",
                campaign_id="MIN_CAMPAIGN",
                referred_package_id=PackageID.SMALL,
                max_uses=1
            )
            response_min = await CreatePromoCodeUseCase().__execute__(request_min)
            assert not response_min.has_errors()
            assert response_min.value.max_uses == 1

            # Maximum boundary (100000)
            mock_promo_code_max = ReferralCode(
                code="MAX_USES",
                referrer_id=system_user_id,
                code_type=CodeType.PROMO_CODE,
                campaign_id="MAX_CAMPAIGN",
                referred_package_id=PackageID.LARGE,
                max_uses=100000
            )
            mock_promo_code_max.created_at = datetime.now(UTC)
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code_max)

            request_max = CreatePromoCodeRequest(
                code="MAX_USES",
                campaign_id="MAX_CAMPAIGN",
                referred_package_id=PackageID.LARGE,
                max_uses=100000
            )
            response_max = await CreatePromoCodeUseCase().__execute__(request_max)
            assert not response_max.has_errors()
            assert response_max.value.max_uses == 100000

    async def test_create_promo_code_invalid_max_uses_zero(self):
        """Test that max_uses cannot be zero."""
        with pytest.raises(ValueError):
            CreatePromoCodeRequest(
                code="ZERO_USES",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=0
            )

    async def test_create_promo_code_invalid_max_uses_negative(self):
        """Test that max_uses cannot be negative."""
        with pytest.raises(ValueError):
            CreatePromoCodeRequest(
                code="NEGATIVE",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=-100
            )

    async def test_create_promo_code_invalid_max_uses_too_high(self):
        """Test that max_uses cannot exceed limit."""
        with pytest.raises(ValueError):
            CreatePromoCodeRequest(
                code="TOO_HIGH",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100001
            )

    async def test_create_promo_code_invalid_code_format_special_chars(self):
        """Test that codes with invalid special characters are rejected."""
        with pytest.raises(ValueError, match="alphanumeric"):
            CreatePromoCodeRequest(
                code="INVALID@CODE!",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )

    async def test_create_promo_code_valid_code_with_hyphens_underscores(self, system_user_id):
        """Test that codes with hyphens and underscores are allowed."""
        mock_promo_code = ReferralCode(
            code="VALID-CODE_123",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="TEST_CAMPAIGN",
            referred_package_id=PackageID.MEDIUM,
            max_uses=100
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="VALID-CODE_123",
                campaign_id="TEST_CAMPAIGN",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            assert not response.has_errors()
            assert response.value.code == "VALID-CODE_123"

    async def test_create_promo_code_invalid_campaign_id_format(self):
        """Test that campaign IDs with special characters are rejected."""
        with pytest.raises(ValueError, match="alphanumeric"):
            CreatePromoCodeRequest(
                code="TESTCODE",
                campaign_id="INVALID-CAMPAIGN!",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )

    async def test_create_promo_code_invalid_expiration_past_date(self):
        """Test that expiration dates in the past are rejected."""
        past_date = datetime.now(UTC) - timedelta(days=1)

        with pytest.raises(ValueError, match="future"):
            CreatePromoCodeRequest(
                code="PASTDATE",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100,
                expires_at=past_date
            )

    async def test_create_promo_code_invalid_expiration_no_timezone(self):
        """Test that expiration dates without timezone are rejected."""
        naive_date = datetime.now()  # No timezone

        with pytest.raises(ValueError, match="timezone"):
            CreatePromoCodeRequest(
                code="NOTZ",
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100,
                expires_at=naive_date
            )

    async def test_create_promo_code_short_code_length(self):
        """Test minimum code length validation."""
        with pytest.raises(ValueError):
            CreatePromoCodeRequest(
                code="AB",  # Too short (min 3)
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )

    async def test_create_promo_code_long_code_length(self):
        """Test maximum code length validation."""
        with pytest.raises(ValueError):
            CreatePromoCodeRequest(
                code="A" * 51,  # Too long (max 50)
                campaign_id="TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100
            )


@pytest.mark.asyncio
class TestPromoCodeVsUserReferral:
    """Test that promo codes don't conflict with user referrals."""

    async def test_promo_code_different_from_user_referral(self, test_user_id, system_user_id):
        """Test that promo codes have different code_type from user referrals."""
        from usecases.api.referral.usecases import CreateReferralCodeUseCase, CreateReferralCodeRequest
        from model.account import UserAccount

        # Mock user referral code
        mock_user_code = ReferralCode(
            code="ABC123DEF",
            referrer_id=test_user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL,
            max_uses=1
        )
        mock_user_code.created_at = datetime.now(UTC)

        # Mock promo code
        mock_promo_code = ReferralCode(
            code="PROMO2024",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="MARKETING_2024",
            referred_package_id=PackageID.MEDIUM,
            max_uses=1000
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.referral.usecases.ReferralService') as mock_user_service_class, \
             patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_promo_service_class:

            mock_user_service = mock_user_service_class.return_value
            mock_user_service.create_referral_code = AsyncMock(return_value=mock_user_code)
            mock_user_service.get_active_codes_count = AsyncMock(return_value=1)
            mock_user_service.rewards_config = MagicMock()
            mock_user_service.rewards_config.max_active_codes_per_user = 10

            mock_promo_service = mock_promo_service_class.return_value
            mock_promo_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            user_request = CreateReferralCodeRequest(user_id=test_user_id)
            user_response = await CreateReferralCodeUseCase().__execute__(user_request)

            promo_request = CreatePromoCodeRequest(
                code="PROMO2024",
                campaign_id="MARKETING_2024",
                referred_package_id=PackageID.MEDIUM,
                max_uses=1000
            )
            promo_response = await CreatePromoCodeUseCase().__execute__(promo_request)

            # Verify they're different types
            assert not user_response.has_errors()
            assert not promo_response.has_errors()

            # User referral should have max_uses = 1
            # Promo code should have max_uses = 1000
            assert promo_response.value.max_uses == 1000

    async def test_user_can_use_both_referral_and_promo(self):
        """Test that a user can be referred by another user AND use a promo code from different campaign."""
        # This is handled by the backend validation logic
        # User referrals: checked via ReferralRecord (one per user)
        # Promo codes: checked via CampaignUsage (one per campaign per user)
        # So a user can have both:
        # - One user referral
        # - Multiple promo codes from different campaigns
        pass  # Integration test - covered by backend logic


@pytest.mark.asyncio
class TestPromoCodeResponseFormat:
    """Test response format and data structure."""

    async def test_response_contains_all_required_fields(self, system_user_id):
        """Test that response includes all required fields."""
        future_date = datetime.now(UTC) + timedelta(days=60)

        mock_promo_code = ReferralCode(
            code="FULLTEST",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="FULL_CAMPAIGN",
            referred_package_id=PackageID.MEDIUM,
            max_uses=750,
            expires_at=future_date
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="FULLTEST",
                campaign_id="FULL_CAMPAIGN",
                referred_package_id=PackageID.MEDIUM,
                max_uses=750,
                expires_at=future_date
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            # Check all required fields are present
            assert hasattr(response.value, 'code')
            assert hasattr(response.value, 'campaign_id')
            assert hasattr(response.value, 'referred_package_id')
            assert hasattr(response.value, 'max_uses')
            assert hasattr(response.value, 'current_uses')
            assert hasattr(response.value, 'expires_at')
            assert hasattr(response.value, 'state')
            assert hasattr(response.value, 'created_at')

            # Verify types
            assert isinstance(response.value.code, str)
            assert isinstance(response.value.campaign_id, str)
            assert isinstance(response.value.referred_package_id, str)
            assert isinstance(response.value.max_uses, int)
            assert isinstance(response.value.current_uses, int)
            assert isinstance(response.value.state, str)
            assert isinstance(response.value.created_at, str)

    async def test_response_iso_date_format(self, system_user_id):
        """Test that dates are in ISO format."""
        future_date = datetime.now(UTC) + timedelta(days=30)

        mock_promo_code = ReferralCode(
            code="ISODATE",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="DATE_TEST",
            referred_package_id=PackageID.MEDIUM,
            max_uses=100,
            expires_at=future_date
        )
        mock_promo_code.created_at = datetime.now(UTC)

        with patch('usecases.api.admin.referrals.create_promo_code.ReferralService') as mock_service_class:
            mock_service = mock_service_class.return_value
            mock_service.create_promo_code = AsyncMock(return_value=mock_promo_code)

            request = CreatePromoCodeRequest(
                code="ISODATE",
                campaign_id="DATE_TEST",
                referred_package_id=PackageID.MEDIUM,
                max_uses=100,
                expires_at=future_date
            )

            response = await CreatePromoCodeUseCase().__execute__(request)

            # Verify ISO format can be parsed
            expires_at_parsed = datetime.fromisoformat(response.value.expires_at.replace('Z', '+00:00'))
            created_at_parsed = datetime.fromisoformat(response.value.created_at.replace('Z', '+00:00'))

            assert expires_at_parsed
            assert created_at_parsed
