"""Test suite for referral domain models."""

import pytest
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import (
    ReferralCode, ReferralRecord, CampaignUsage, ReferralStatus, 
    ReferralCodeState, CodeType, ReferralRewards
)
from model.traffic.package import PackageID


class TestReferralCode:
    """Test cases for ReferralCode model."""
    
    def test_create_user_referral_code(self, test_user_id):
        """Test creating a user referral code."""
        code = ReferralCode(
            code="TEST123",
            referrer_id=test_user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL,
            max_uses=1
        )
        
        assert code.code == "TEST123"
        assert code.referrer_id == test_user_id
        assert code.code_type == CodeType.USER_REFERRAL
        assert code.referrer_package_id == PackageID.SMALL
        assert code.referred_package_id == PackageID.SMALL
        assert code.max_uses == 1
        assert code.current_uses == 0
        assert code.is_active is True
        assert code.state == ReferralCodeState.ACTIVE
        assert code.campaign_id is None
    
    def test_create_promo_code(self, system_user_id):
        """Test creating a promo code."""
        code = ReferralCode(
            code="PROMO100",
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="VPN_BOOST_2025",
            referrer_package_id=None,
            referred_package_id=PackageID.LARGE,
            max_uses=1000
        )
        
        assert code.code == "PROMO100"
        assert code.referrer_id == system_user_id
        assert code.code_type == CodeType.PROMO_CODE
        assert code.campaign_id == "VPN_BOOST_2025"
        assert code.referrer_package_id is None
        assert code.referred_package_id == PackageID.LARGE
        assert code.max_uses == 1000
        assert code.current_uses == 0
    
    def test_is_valid_active_code(self, sample_user_referral_code):
        """Test is_valid for an active code."""
        assert sample_user_referral_code.is_valid() is True
    
    def test_is_valid_expired_code(self, sample_expired_referral_code):
        """Test is_valid for an expired code."""
        # The code should be marked as expired when is_valid is called
        assert sample_expired_referral_code.is_valid() is False
        assert sample_expired_referral_code.state == ReferralCodeState.EXPIRED
    
    def test_is_valid_completed_code(self, sample_completed_referral_code):
        """Test is_valid for a completed code."""
        assert sample_completed_referral_code.is_valid() is False
    
    def test_is_valid_inactive_code(self, sample_user_referral_code):
        """Test is_valid for an inactive code."""
        sample_user_referral_code.is_active = False
        assert sample_user_referral_code.is_valid() is False
    
    def test_is_valid_max_uses_reached(self, sample_user_referral_code):
        """Test is_valid when max uses reached."""
        sample_user_referral_code.current_uses = 1
        # Should mark as completed when checking validity
        assert sample_user_referral_code.is_valid() is False
        assert sample_user_referral_code.state == ReferralCodeState.COMPLETED
    
    def test_can_be_used_by_different_user(self, sample_user_referral_code, test_user_id):
        """Test can_be_used_by for a different user (valid case)."""
        assert sample_user_referral_code.can_be_used_by(test_user_id) is True
    
    def test_can_be_used_by_same_user(self, sample_user_referral_code, referrer_user_id):
        """Test can_be_used_by for same user (self-referral prevention)."""
        assert sample_user_referral_code.can_be_used_by(referrer_user_id) is False
    
    def test_can_be_used_by_promo_code(self, sample_promo_code, test_user_id):
        """Test can_be_used_by for promo codes (always allowed for any user)."""
        assert sample_promo_code.can_be_used_by(test_user_id) is True
        # Even system user can use promo codes
        assert sample_promo_code.can_be_used_by(sample_promo_code.referrer_id) is True
    
    def test_can_be_used_by_invalid_code(self, sample_expired_referral_code, test_user_id):
        """Test can_be_used_by for invalid code."""
        assert sample_expired_referral_code.can_be_used_by(test_user_id) is False
    
    def test_is_promo_code(self, sample_promo_code):
        """Test is_promo_code method."""
        assert sample_promo_code.is_promo_code() is True
    
    def test_is_user_referral(self, sample_user_referral_code):
        """Test is_user_referral method."""
        assert sample_user_referral_code.is_user_referral() is True
    
    def test_mark_as_completed(self, sample_user_referral_code):
        """Test mark_as_completed method."""
        sample_user_referral_code.mark_as_completed()
        
        assert sample_user_referral_code.state == ReferralCodeState.COMPLETED
        assert sample_user_referral_code.is_active is False
        assert sample_user_referral_code.current_uses == sample_user_referral_code.max_uses
    
    def test_mark_as_expired(self, sample_user_referral_code):
        """Test mark_as_expired method."""
        sample_user_referral_code.mark_as_expired()
        
        assert sample_user_referral_code.state == ReferralCodeState.EXPIRED
        assert sample_user_referral_code.is_active is False
    
    def test_is_pending(self, sample_user_referral_code):
        """Test is_pending method."""
        assert sample_user_referral_code.is_pending() is True
        
        sample_user_referral_code.mark_as_completed()
        assert sample_user_referral_code.is_pending() is False


class TestReferralRecord:
    """Test cases for ReferralRecord model."""
    
    def test_create_user_referral_record(self, test_user_id, referrer_user_id):
        """Test creating a user referral record."""
        record = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=referrer_user_id,
            referred_id=test_user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )
        
        assert record.referrer_id == referrer_user_id
        assert record.referred_id == test_user_id
        assert record.code_type == CodeType.USER_REFERRAL
        assert record.referrer_package_id == PackageID.SMALL
        assert record.referred_package_id == PackageID.SMALL
        assert record.status == ReferralStatus.PENDING
        assert record.campaign_id is None
        assert record.completed_at is None
        assert record.reward_granted_at is None
    
    def test_create_promo_code_record(self, test_user_id, system_user_id):
        """Test creating a promo code record."""
        record = ReferralRecord(
            referral_code_id=uuid4(),
            referrer_id=system_user_id,
            referred_id=test_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id="VPN_BOOST_2025",
            referrer_package_id=None,
            referred_package_id=PackageID.LARGE
        )
        
        assert record.referrer_id == system_user_id
        assert record.referred_id == test_user_id
        assert record.code_type == CodeType.PROMO_CODE
        assert record.campaign_id == "VPN_BOOST_2025"
        assert record.referrer_package_id is None
        assert record.referred_package_id == PackageID.LARGE
    
    def test_mark_completed(self):
        """Test mark_completed method."""
        record = ReferralRecord(
            referral_code_id=uuid4(),
            referred_id=uuid4(),
            code_type=CodeType.USER_REFERRAL,
            referred_package_id=PackageID.SMALL
        )
        
        record.mark_completed()
        
        assert record.status == ReferralStatus.COMPLETED
        assert record.completed_at is not None
        assert isinstance(record.completed_at, datetime)
    
    def test_mark_reward_granted(self):
        """Test mark_reward_granted method."""
        record = ReferralRecord(
            referral_code_id=uuid4(),
            referred_id=uuid4(),
            code_type=CodeType.USER_REFERRAL,
            referred_package_id=PackageID.SMALL
        )
        
        record.mark_reward_granted()
        
        assert record.reward_granted_at is not None
        assert isinstance(record.reward_granted_at, datetime)


class TestCampaignUsage:
    """Test cases for CampaignUsage model."""
    
    def test_create_campaign_usage(self, test_user_id):
        """Test creating campaign usage record."""
        usage = CampaignUsage(
            user_id=test_user_id,
            campaign_id="VPN_BOOST_2025",
            referral_code_used="PROMO100"
        )
        
        assert usage.user_id == test_user_id
        assert usage.campaign_id == "VPN_BOOST_2025"
        assert usage.referral_code_used == "PROMO100"
        assert usage.used_at is not None
        assert isinstance(usage.used_at, datetime)


class TestReferralRewards:
    """Test cases for ReferralRewards configuration model."""
    
    def test_default_configuration(self):
        """Test default rewards configuration."""
        rewards = ReferralRewards()
        
        assert rewards.referrer_package_id == PackageID.SMALL
        assert rewards.referred_package_id == PackageID.SMALL
        assert rewards.max_active_codes_per_user == 10
        assert rewards.code_expiry_days == 30
        assert rewards.max_referrals_per_user == 10  # Deprecated field
    
    def test_custom_configuration(self):
        """Test custom rewards configuration."""
        rewards = ReferralRewards(
            referrer_package_id=PackageID.LARGE,
            referred_package_id=PackageID.MEDIUM,
            max_active_codes_per_user=5,
            code_expiry_days=60
        )
        
        assert rewards.referrer_package_id == PackageID.LARGE
        assert rewards.referred_package_id == PackageID.MEDIUM
        assert rewards.max_active_codes_per_user == 5
        assert rewards.code_expiry_days == 60


class TestEnums:
    """Test cases for referral enums."""
    
    def test_referral_status_enum(self):
        """Test ReferralStatus enum values."""
        assert ReferralStatus.PENDING.value == "pending"
        assert ReferralStatus.COMPLETED.value == "completed"
        assert ReferralStatus.EXPIRED.value == "expired"
        assert ReferralStatus.INVALID.value == "invalid"
    
    def test_referral_code_state_enum(self):
        """Test ReferralCodeState enum values."""
        assert ReferralCodeState.ACTIVE.value == "active"
        assert ReferralCodeState.COMPLETED.value == "completed"
        assert ReferralCodeState.EXPIRED.value == "expired"
        assert ReferralCodeState.DISABLED.value == "disabled"
    
    def test_code_type_enum(self):
        """Test CodeType enum values."""
        assert CodeType.USER_REFERRAL.value == "user_referral"
        assert CodeType.PROMO_CODE.value == "promo_code"
