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


class GetActiveCodesRequest(BaseUseCaseRequest):
    user_id: UUID


class GetActiveCodesResponse(BaseUseCaseResponseData):
    active_codes: List[ReferralCodeInfo]
    count: int
    max_allowed: int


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

class InvitedUserInfo(BaseModel):
    user_id: str
    package_id: str

class GetInvitedUsersRequest(BaseUseCaseRequest):
    user_id: UUID

class GetInvitedUsersResponse(BaseUseCaseResponseData):
    invited_users: List[InvitedUserInfo]
    deferred_rewards: List[DeferredReferrerReward]
    