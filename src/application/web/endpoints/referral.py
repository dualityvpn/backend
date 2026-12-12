from uuid import UUID
from fastapi import APIRouter, Security, Response, Body, Query
from model.account import AccessScopes
from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.model import Token
from settings import Settings

from usecases.api.referral.usecases import (
    CreateReferralCodeUseCase, CreateReferralCodeRequest, CreateReferralCodeResponse,
    ValidateReferralCodeUseCase, ValidateReferralCodeRequest, ValidateReferralCodeResponse,
    GetActiveCodesUseCase, GetActiveCodesRequest, GetActiveCodesResponse,
    GetAllCodesUseCase, GetAllCodesRequest, GetAllCodesResponse,
    ApplyReferralCodeUseCase, ApplyReferralCodeRequest, ApplyReferralCodeResponse,
    ClaimDeferredRewardUseCase, ClaimDeferredRewardRequest, ClaimDeferredRewardResponse,
    GetDeferredRewardsUseCase, GetDeferredRewardsRequest, GetDeferredRewardsResponse,
    GetInvitedUsersUseCase, GetInvitedUsersRequest, GetInvitedUsersResponse,
)

router_v1 = APIRouter(prefix="/v1/referral")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Referral",
        "description": "User referral program management",
    }
]


@router_v1.post("/code", response_model=APIResponse[CreateReferralCodeResponse], tags=["Referral"])
async def create_referral_code(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Create referral code
    """
    request = CreateReferralCodeRequest(user_id=token.user_id)
    response = await CreateReferralCodeUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/validate", response_model=APIResponse[ValidateReferralCodeResponse], tags=["Referral"])
async def validate_referral_code(
    referral_code: str = Body(None, description="Referral code to validate"),
    referrer_user_id: UUID = Body(None, description="User ID of referrer"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Validate a referral code by either code string or referrer user ID.
    Exactly one of referral_code or referrer_user_id must be provided.
    """
    request = ValidateReferralCodeRequest(
        referral_code=referral_code,
        referrer_user_id=referrer_user_id,
        user_id=token.user_id
    )
    response = await ValidateReferralCodeUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/apply", response_model=APIResponse[ApplyReferralCodeResponse], tags=["Referral"])
async def apply_referral_code(
    referral_code: str = Body(None, description="Referral code to apply"),
    referrer_user_id: UUID = Body(None, description="User ID of referrer"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Apply a referral code by code string, referrer user ID or both.
    When both are provided, the promo code and the referrer are applied separately.
    """
    request = ApplyReferralCodeRequest(
        referral_code=referral_code,
        referrer_user_id=referrer_user_id,
        user_id=token.user_id
    )
    response = await ApplyReferralCodeUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/codes/active", response_model=APIResponse[GetActiveCodesResponse], tags=["Referral"])
async def get_active_codes(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Get user's active referral codes
    """
    request = GetActiveCodesRequest(user_id=token.user_id)
    response = await GetActiveCodesUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/codes/all", response_model=APIResponse[GetAllCodesResponse], tags=["Referral"])
async def get_all_codes(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Get all user's referral codes (active and historical)
    """
    request = GetAllCodesRequest(user_id=token.user_id)
    response = await GetAllCodesUseCase().execute(request)
    return RestApiInterface.make_response(response)
    
@router_v1.post("/deferred_rewards/{deferred_reward_id}/claim", response_model=APIResponse[ClaimDeferredRewardResponse], tags=["Referral"])
async def claim_deferred_reward(
    deferred_reward_id: UUID,
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Claim a deferred reward
    """
    request = ClaimDeferredRewardRequest(deferred_reward_id=deferred_reward_id, user_id=token.user_id)
    response = await ClaimDeferredRewardUseCase().execute(request)
    return RestApiInterface.make_response(response)

@router_v1.get("/deferred_rewards", response_model=APIResponse[GetDeferredRewardsResponse], tags=["Referral"])
async def get_deferred_rewards(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Get all deferred rewards for a user
    """
    request = GetDeferredRewardsRequest(user_id=token.user_id)
    response = await GetDeferredRewardsUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/invited_users", response_model=APIResponse[GetInvitedUsersResponse], tags=["Referral"])
async def get_invited_users(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Get list of users invited by current user (referrer)
    Includes referral status, rewards, and deferred rewards
    """
    request = GetInvitedUsersRequest(user_id=token.user_id)
    response = await GetInvitedUsersUseCase().execute(request)
    return RestApiInterface.make_response(response)

