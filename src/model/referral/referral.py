from enum import Enum
from uuid import UUID, uuid4
from datetime import datetime, UTC
from typing import Optional
from pydantic import Field, BaseModel
from sdk.domain import BaseDomain
from model.traffic.package import PackageID
from model.traffic.package_code import StoredPackageID

# The symbols a generated code is made of: capitals and digits without the ones read alike (0 O, 1 I).
CODE_ALPHABET = "".join(symbol for symbol in "ABCDEFGHIJKLMNOPQRSTUVWXYZ23456789" if symbol not in "OI")

class ReferralStatus(Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    EXPIRED = "expired"
    INVALID = "invalid"


class ReferralCodeState(Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    EXPIRED = "expired"
    DISABLED = "disabled"


class CodeType(Enum):
    USER_REFERRAL = "user_referral"
    PROMO_CODE = "promo_code"

class ReferralCode(BaseDomain):
    """Referral code model for user invitations and promo campaigns"""
    
    @classmethod
    def identity(cls) -> str:
        return "referral_codes"
    
    uuid: UUID = Field(default_factory=uuid4)
    code: str = Field(..., description="Unique referral code")
    referrer_id: Optional[UUID] = Field(default=None, description="User ID who created the referral code (None for promo codes)")
    code_type: CodeType = Field(default=CodeType.USER_REFERRAL, description="Type of referral code")
    campaign_id: Optional[str] = Field(default=None, description="Campaign identifier for promo codes")
    
    # Dynamic rewards per code
    referrer_package_id: Optional[StoredPackageID] = Field(default=None, description="Package for referrer reward (None for promo codes)")
    referred_package_id: StoredPackageID = Field(..., description="Package for referred user reward")
    
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: Optional[datetime] = Field(default=None, description="Expiration date for the code")
    max_uses: int = Field(default=1, description="Maximum number of times this code can be used")
    current_uses: int = Field(default=0, description="Number of times this code has been used")
    is_active: bool = Field(default=True, description="Whether the code is currently active")
    state: ReferralCodeState = Field(default=ReferralCodeState.ACTIVE, description="Current state of the referral code")

    def is_valid(self) -> bool:
        """Check if the referral code is valid for use"""
        if not self.is_active or self.state != ReferralCodeState.ACTIVE:
            return False
        
        if self.expires_at and datetime.now(UTC) > self.expires_at:
            self.state = ReferralCodeState.EXPIRED
            return False
            
        if self.current_uses >= self.max_uses:
            self.state = ReferralCodeState.COMPLETED
            return False
            
        return True

    def can_be_used_by(self, user_id: UUID) -> bool:
        """Check if a specific user can use this referral code"""
        if not self.is_valid():
            return False
            
        # For user referrals: users cannot refer themselves
        if self.code_type == CodeType.USER_REFERRAL and self.referrer_id:
            return self.referrer_id != user_id
            
        # For promo codes: any user can use them
        return True

    def is_promo_code(self) -> bool:
        """Check if this is a promo code"""
        return self.code_type == CodeType.PROMO_CODE

    def is_user_referral(self) -> bool:
        """Check if this is a user referral code"""
        return self.code_type == CodeType.USER_REFERRAL

    def mark_as_completed(self) -> None:
        """Mark the referral code as completed and deactivate it"""
        self.state = ReferralCodeState.COMPLETED
        self.is_active = False
        self.current_uses = self.max_uses

    def mark_as_expired(self) -> None:
        """Mark the referral code as expired"""
        self.state = ReferralCodeState.EXPIRED
        self.is_active = False

    def is_pending(self) -> bool:
        """Check if the code is in active/pending state"""
        return self.state == ReferralCodeState.ACTIVE and self.is_active


class ReferralRecord(BaseDomain):
    """Record of a completed referral"""
    
    @classmethod
    def identity(cls) -> str:
        return "referral_records"
    
    uuid: UUID = Field(default_factory=uuid4)
    referral_code_id: UUID = Field(..., description="ID of the referral code used")
    referrer_id: Optional[UUID] = Field(default=None, description="User ID who referred (None for promo codes)")
    referred_id: UUID = Field(..., description="User ID who was referred")
    code_type: CodeType = Field(..., description="Type of referral code used")
    campaign_id: Optional[str] = Field(default=None, description="Campaign identifier for promo codes")
    status: ReferralStatus = Field(default=ReferralStatus.PENDING)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: Optional[datetime] = Field(default=None)
    reward_granted_at: Optional[datetime] = Field(default=None)
    
    # Package-based rewards (required - every referral must have defined rewards)
    referrer_package_id: Optional[StoredPackageID] = Field(default=None, description="Package ID awarded to referrer (None for promo codes)")
    referred_package_id: StoredPackageID = Field(..., description="Package ID awarded to referred user")

    def mark_completed(self) -> None:
        """Mark the referral as completed"""
        self.status = ReferralStatus.COMPLETED
        self.completed_at = datetime.now(UTC)

    def mark_reward_granted(self) -> None:
        """Mark that rewards have been distributed"""
        self.reward_granted_at = datetime.now(UTC)


class CampaignUsage(BaseDomain):
    """Track which campaigns a user has already used"""
    
    @classmethod
    def identity(cls) -> str:
        return "campaign_usage"
    
    uuid: UUID = Field(default_factory=uuid4)
    user_id: UUID = Field(..., description="User who used the campaign")
    campaign_id: str = Field(..., description="Campaign identifier")
    used_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    referral_code_used: str = Field(..., description="The specific code used from this campaign")

class ReferralRewards(BaseModel):
    """Configuration for referral rewards using package IDs"""
    
    referrer_package_id: PackageID = Field(default=PackageID.SMALL, description="Package for referrer reward")
    referred_package_id: PackageID = Field(default=PackageID.SMALL, description="Package for referred user reward")
    max_active_codes_per_user: int = Field(default=10, description="Maximum active referral codes per user")
    code_expiry_days: int = Field(default=30, description="Days until referral code expires")

    max_referrals_per_user: int = Field(default=10, description="Deprecated: use max_active_codes_per_user instead")
