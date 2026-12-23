from enum import Enum
from uuid import UUID, uuid4
from datetime import datetime, UTC
from typing import Optional
from pydantic import Field
from sdk.domain.base import BaseDomain


# Adapty knows the premium of a referrer's reward under this prefix and the reward's id: one transaction per reward,
# so a retry registers the same period again. Neither a voucher's id (32 hex digits) nor a premium trial's.
REFERRER_REWARD_TRANSACTION_PREFIX = "referral-reward-"


def referrer_reward_transaction_id(reward_id: UUID) -> str:
    """The id Adapty knows the premium of a referrer's reward under."""
    return REFERRER_REWARD_TRANSACTION_PREFIX + reward_id.hex


def is_referrer_reward_transaction(transaction_id: str | None) -> bool:
    """The Adapty transaction is the premium of a referrer's reward (no purchase: nobody paid for it)."""
    return bool(transaction_id) and transaction_id.startswith(REFERRER_REWARD_TRANSACTION_PREFIX)


class DeferredRewardStatus(str, Enum):
    """Status of a deferred referrer reward"""
    AWAITING_PAYMENT = "awaiting_payment"  # The referred account has not made its first paid purchase yet
    PENDING = "pending"      # Reward is waiting to be claimed
    CLAIMED = "claimed"      # Reward has been successfully claimed
    EXPIRED = "expired"      # Reward expired before being claimed
    FAILED = "failed"        # Failed to claim reward
    REFUSED = "refused"      # The referred account is the referrer's own: no payment of it earns a reward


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

    # A reward of a person's referral code: earned by the referred account's first paid purchase
    referred_id: Optional[UUID] = Field(default=None, description="The account whose first paid purchase earns it; "
                                                                  "None: a reward made before rewards were earned so")
    premium_days: Optional[int] = Field(default=None, description="Days of premium it gives; None: its package")
    earned_at: Optional[datetime] = Field(default=None, description="When the referred account first paid")
    earned_year: Optional[int] = Field(default=None, description="The calendar year (UTC) of earned_at, of the cap")
    product_id: Optional[str] = Field(default=None, description="Config product id of the premium given")
    transaction_id: Optional[str] = Field(default=None, description="referrer_reward_transaction_id of the premium "
                                                                    "given; None: none given yet")
    access_until: Optional[datetime] = Field(default=None, description="The end of the premium, as Adapty reported it")
    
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
