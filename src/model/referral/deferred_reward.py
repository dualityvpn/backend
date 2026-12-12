from enum import Enum
from uuid import UUID, uuid4
from datetime import datetime, UTC
from typing import Optional
from pydantic import Field
from sdk.domain.base import BaseDomain


class DeferredRewardStatus(str, Enum):
    """Status of a deferred referrer reward"""
    PENDING = "pending"      # Reward is waiting to be claimed
    CLAIMED = "claimed"      # Reward has been successfully claimed
    EXPIRED = "expired"      # Reward expired before being claimed
    FAILED = "failed"        # Failed to claim reward


class DeferredReferrerReward(BaseDomain):
    """Model for storing deferred referrer rewards that can be claimed later"""
    
    @classmethod
    def identity(cls) -> str:
        return "deferred_referrer_rewards"
    
    uuid: UUID = Field(default_factory=uuid4)
    referrer_id: UUID = Field(..., description="User ID who referred someone")
    reward_package_id: str = Field(..., description="Package ID for the reward")
    
    # Reward details
    status: DeferredRewardStatus = Field(default=DeferredRewardStatus.PENDING, description="Current status of the reward")
    expires_at: Optional[datetime] = Field(default=None, description="When the reward expires if not claimed")
    claimed_at: Optional[datetime] = Field(default=None, description="When the reward was claimed")
    
    # Metadata
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    
    # Optional fields for tracking
    referral_record_id: Optional[UUID] = Field(default=None, description="ID of the referral record that generated this reward")
    campaign_id: Optional[str] = Field(default=None, description="Campaign ID if this was from a promo code")
    
    def is_expired(self) -> bool:
        """Check if the reward has expired"""
        if not self.expires_at:
            return False
        return datetime.now(UTC) > self.expires_at
    
    def can_claim(self) -> bool:
        """Check if the reward can be claimed"""
        return (
            self.status == DeferredRewardStatus.PENDING and 
            not self.is_expired()
        )
    
    def mark_claimed(self) -> None:
        """Mark the reward as claimed"""
        self.status = DeferredRewardStatus.CLAIMED
        self.claimed_at = datetime.now(UTC)
        self.updated_at = datetime.now(UTC)
    
    def mark_expired(self) -> None:
        """Mark the reward as expired"""
        self.status = DeferredRewardStatus.EXPIRED
        self.updated_at = datetime.now(UTC)
    
    def mark_failed(self) -> None:
        """Mark the reward as failed"""
        self.status = DeferredRewardStatus.FAILED
        self.updated_at = datetime.now(UTC)
