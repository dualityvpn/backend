from datetime import datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel, Field
from sdk.usecase import BaseUseCaseRequest, BaseUseCaseResponseData
from model.referral.deferred_reward import DeferredReferrerReward

class CreateReferralCodeRequest(BaseUseCaseRequest):
    user_id: UUID


class CreateReferralCodeResponse(BaseUseCaseResponseData):
    referral_code: str
    share_url: str = Field(description="The page to share the code by: the site's /r/<CODE>")
    expires_at: Optional[str] = None
    max_uses: int
    current_uses: int
    state: str
    active_codes_count: int
    can_create_more: bool

class ValidateReferralCodeRequest(BaseUseCaseRequest):
    referral_code: Optional[str] = None
    referrer_user_id: Optional[UUID] = None
    user_id: UUID


class ValidateReferralCodeResponse(BaseUseCaseResponseData):
    is_valid: bool

class ReferralCodeInfo(BaseModel):
    id: str
    code: str
    state: str
    created_at: str
    expires_at: Optional[str] = None
    max_uses: int
    current_uses: int
    is_active: bool
    share_url: str = Field(description="The page to share the code by: the site's /r/<CODE>")


class ReferralPremiumTerms(BaseModel):
    """What a person's referral code gives (the catalogue's ``referral`` premium)."""
    referred_premium_days: int = Field(description="Days of premium the account that enters the code gets at its "
                                                   "first VPN connection, once per device")
    referrer_premium_days: int = Field(description="Days of premium the referrer gets when that account first pays")
    referrer_rewards_per_year: int = Field(description="Most rewards a referrer earns in a calendar year (UTC)")
    referrer_rewards_left: int = Field(description="Rewards the account can still earn this year")


class GetActiveCodesRequest(BaseUseCaseRequest):
    user_id: UUID


class GetActiveCodesResponse(BaseUseCaseResponseData):
    active_codes: List[ReferralCodeInfo]
    count: int
    max_allowed: int
    premium: Optional[ReferralPremiumTerms] = Field(
        default=None, description="What a person's referral code gives; None: the catalogue gives no premium")


class GetAllCodesRequest(BaseUseCaseRequest):
    user_id: UUID


class GetAllCodesResponse(BaseUseCaseResponseData):
    all_codes: List[ReferralCodeInfo]
    active_count: int
    total_count: int
    max_allowed: int

class ProcessReferralRequest(BaseUseCaseRequest):
    """Internal request for processing referral during signup"""
    referral_code: Optional[str] = None
    referrer_user_id: Optional[UUID] = None
    referred_user_id: UUID


class ProcessReferralResponse(BaseUseCaseResponseData):
    success: bool
    referrer_package_id: str
    referred_package_id: str
    premium_until: Optional[datetime] = Field(
        default=None, description="End of the premium trial a partner's code gave (its package was not given)")
    premium_days_on_connection: Optional[int] = Field(
        default=None, description="Days of premium a person's referral code gives at the account's first VPN "
                                  "connection (its package when a subscription runs then); None: a promo code, "
                                  "or no premium in the catalogue")


class ApplyReferralCodeRequest(BaseUseCaseRequest):
    """Request for applying referral code to an existing user"""
    referral_code: Optional[str] = None
    referrer_user_id: Optional[UUID] = None
    user_id: UUID


class ApplyReferralCodeResponse(BaseUseCaseResponseData):
    success: bool
    referrer_package_id: str
    referred_package_id: str
    referrer_id: Optional[str] = None
    premium_until: Optional[datetime] = Field(
        default=None, description="End of the premium trial a partner's code gave (its package was not given)")
    premium_days_on_connection: Optional[int] = Field(
        default=None, description="Days of premium a person's referral code gives at the account's first VPN "
                                  "connection (its package when a subscription runs then); None: a promo code, "
                                  "or no premium in the catalogue")
    
class GetDeferredRewardsRequest(BaseUseCaseRequest):
    user_id: UUID
    
class GetDeferredRewardsResponse(BaseUseCaseResponseData):
    deferred_rewards: List[DeferredReferrerReward] = []
    
class ClaimDeferredRewardRequest(BaseUseCaseRequest):
    user_id: UUID
    deferred_reward_id: UUID

class ClaimDeferredRewardResponse(BaseUseCaseRequest):
    success: bool
    reward_package_id: str
    user_id: UUID
    premium_until: Optional[datetime] = Field(default=None, description="End of the premium the reward gave; None: "
                                                                        "it gave its package")

class InvitedUserInfo(BaseModel):
    user_id: str
    package_id: str

class GetInvitedUsersRequest(BaseUseCaseRequest):
    user_id: UUID

class GetInvitedUsersResponse(BaseUseCaseResponseData):
    invited_users: List[InvitedUserInfo]
    deferred_rewards: List[DeferredReferrerReward]
    