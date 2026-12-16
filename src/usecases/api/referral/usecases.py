from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from duality_config.catalog import InstalledConfig, ReferralPremium

from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.premium_trial import referral_premium_period
from usecases.api.referral.service import ReferralService
from usecases.api.referral.models import (
    CreateReferralCodeRequest, CreateReferralCodeResponse,
    ValidateReferralCodeRequest, ValidateReferralCodeResponse,
    GetActiveCodesRequest, GetActiveCodesResponse,
    GetAllCodesRequest, GetAllCodesResponse,
    ProcessReferralRequest, ProcessReferralResponse,
    ApplyReferralCodeRequest, ApplyReferralCodeResponse,
    ReferralCodeInfo,
    ClaimDeferredRewardRequest, ClaimDeferredRewardResponse,
    GetDeferredRewardsRequest, GetDeferredRewardsResponse,
    GetInvitedUsersRequest, GetInvitedUsersResponse, InvitedUserInfo,
    ReferralPremiumTerms,
)
from .exceptions import UserNotFound
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from model.referral import ReferralCode
from model.traffic.package_code import package_code


def premium_days_on_connection(referral_code: ReferralCode) -> int | None:
    """Days of premium a person's referral code gives at the account's first VPN connection; None for a promo code."""
    premium: ReferralPremium | None = InstalledConfig.referral().premium
    if not referral_code.is_user_referral() or premium is None \
            or referral_premium_period(premium.referred_premium_days) is None:
        return None
    return premium.referred_premium_days


async def referral_premium_terms(service: ReferralService, user_id: UUID) -> ReferralPremiumTerms | None:
    """What a person's referral code gives, and the account's rewards left this year; None: no premium."""
    premium: ReferralPremium | None = InstalledConfig.referral().premium
    if premium is None or referral_premium_period(premium.referred_premium_days) is None:
        return None
    earned = await service.count_earned_rewards(user_id, datetime.now(UTC).year)
    return ReferralPremiumTerms(
        referred_premium_days=premium.referred_premium_days,
        referrer_premium_days=premium.referrer_premium_days,
        referrer_rewards_per_year=premium.referrer_rewards_per_year,
        referrer_rewards_left=max(0, premium.referrer_rewards_per_year - earned),
    )


class CreateReferralCodeUseCase(BaseUseCase):
    """Create a referral code for a user"""
    
    async def __execute__(
        self: Self,
        request: CreateReferralCodeRequest,
    ) -> BaseUseCaseResponse[CreateReferralCodeResponse]:
        service = ReferralService()

        referral_code = await service.create_referral_code(request.user_id)
        active_codes_count = await service.get_active_codes_count(request.user_id)
        
        return BaseUseCaseResponse(CreateReferralCodeResponse(
            referral_code=referral_code.code,
            share_url=BasePartnerUseCase.share_link_of(referral_code.code),
            expires_at=referral_code.expires_at.isoformat() if referral_code.expires_at else None,
            max_uses=referral_code.max_uses,
            current_uses=referral_code.current_uses,
            state=referral_code.state.value,
            active_codes_count=active_codes_count,
            can_create_more=active_codes_count < service.rewards_config.max_active_codes_per_user
        ))


class ValidateReferralCodeUseCase(BaseUseCase):
    """Validate a referral code"""

    async def __execute__(
        self: Self,
        request: ValidateReferralCodeRequest,
    ) -> BaseUseCaseResponse[ValidateReferralCodeResponse]:
        service = ReferralService()

        await service.validate_referral_code(
            code=request.referral_code,
            referrer_user_id=request.referrer_user_id,
            referred_user_id=request.user_id,
            auto_create_code=False  # Validation only - don't create codes
        )

        return BaseUseCaseResponse(ValidateReferralCodeResponse(is_valid=True))


class GetActiveCodesUseCase(BaseUseCase):
    """Get active referral codes for a user"""
    
    async def __execute__(
        self: Self,
        request: GetActiveCodesRequest,
    ) -> BaseUseCaseResponse[GetActiveCodesResponse]:
        service = ReferralService()
        
        # Clean up expired codes first
        await service.cleanup_expired_codes(request.user_id)
        
        active_codes = await service.get_user_active_codes(request.user_id)
        
        codes_info = [
            ReferralCodeInfo(
                id=str(code.uuid),
                code=code.code,
                state=code.state.value,
                created_at=code.created_at.isoformat(),
                expires_at=code.expires_at.isoformat() if code.expires_at else None,
                max_uses=code.max_uses,
                current_uses=code.current_uses,
                is_active=code.is_active,
                share_url=BasePartnerUseCase.share_link_of(code.code),
            )
            for code in active_codes
        ]
        
        return BaseUseCaseResponse(GetActiveCodesResponse(
            active_codes=codes_info,
            count=len(codes_info),
            max_allowed=service.rewards_config.max_active_codes_per_user,
            premium=await referral_premium_terms(service, request.user_id),
        ))


class GetAllCodesUseCase(BaseUseCase):
    """Get all referral codes (active and historical) for a user"""
    
    async def __execute__(
        self: Self,
        request: GetAllCodesRequest,
    ) -> BaseUseCaseResponse[GetAllCodesResponse]:
        service = ReferralService()
        
        # Clean up expired codes first
        await service.cleanup_expired_codes(request.user_id)
        
        all_codes = await service.get_user_all_codes(request.user_id)
        active_codes = await service.get_user_active_codes(request.user_id)
        
        codes_info = [
            ReferralCodeInfo(
                id=str(code.uuid),
                code=code.code,
                state=code.state.value,
                created_at=code.created_at.isoformat(),
                expires_at=code.expires_at.isoformat() if code.expires_at else None,
                max_uses=code.max_uses,
                current_uses=code.current_uses,
                is_active=code.is_active,
                share_url=BasePartnerUseCase.share_link_of(code.code),
            )
            for code in all_codes
        ]
        
        return BaseUseCaseResponse(GetAllCodesResponse(
            all_codes=codes_info,
            active_count=len(active_codes),
            total_count=len(codes_info),
            max_allowed=service.rewards_config.max_active_codes_per_user
        ))


class ProcessReferralUseCase(BaseUseCase):
    """Process a referral during signup and distribute rewards"""

    async def __execute__(
        self: Self,
        request: ProcessReferralRequest,
    ) -> BaseUseCaseResponse[ProcessReferralResponse]:
        service = ReferralService()

        # An invite link can carry a promo code and the referrer together; apply the promo code
        # on its own so that neither of them blocks the other.
        if request.referral_code and request.referrer_user_id:
            await ProcessReferralUseCase().execute(ProcessReferralRequest(
                referral_code=request.referral_code,
                referred_user_id=request.referred_user_id
            ))
            request = ProcessReferralRequest(
                referrer_user_id=request.referrer_user_id,
                referred_user_id=request.referred_user_id
            )

        referral_code = await service.validate_referral_code(
            code=request.referral_code,
            referrer_user_id=request.referrer_user_id,
            referred_user_id=request.referred_user_id,
            auto_create_code=True  # Auto-create code if referrer has none
        )

        referral_record = await service.process_referral(referral_code, request.referred_user_id)
        premium_until = await service.reward_code_entry(referral_code, referral_record)

        return BaseUseCaseResponse(ProcessReferralResponse(
            success=True,
            referrer_package_id=package_code(referral_code.referrer_package_id) if referral_code.referrer_package_id else "",
            referred_package_id=package_code(referral_code.referred_package_id),
            premium_until=premium_until,
            premium_days_on_connection=premium_days_on_connection(referral_code),
        ))


class ApplyReferralCodeUseCase(BaseUseCase):
    """Apply a referral code to an existing user"""

    async def __execute__(
        self: Self,
        request: ApplyReferralCodeRequest,
    ) -> BaseUseCaseResponse[ApplyReferralCodeResponse]:
        service = ReferralService()

        # Check if user exists and is valid
        user_storage = get_user_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.user_id)}))
        user = await user_storage.get_single(spec=spec)

        if not user:
            raise UserNotFound()

        # Same as on signup: a promo code that came with the referrer is applied on its own.
        if request.referral_code and request.referrer_user_id:
            await ApplyReferralCodeUseCase().execute(ApplyReferralCodeRequest(
                referral_code=request.referral_code,
                user_id=request.user_id
            ))
            request = ApplyReferralCodeRequest(
                referrer_user_id=request.referrer_user_id,
                user_id=request.user_id
            )

        referral_code = await service.validate_referral_code(
            code=request.referral_code,
            referrer_user_id=request.referrer_user_id,
            referred_user_id=request.user_id,
            auto_create_code=True  # Auto-create code if referrer has none
        )

        referral_record = await service.process_referral(referral_code, request.user_id)
        premium_until = await service.reward_code_entry(referral_code, referral_record)

        self.logger.info(f"Successfully applied referral code: {referral_code.referrer_id} -> {request.user_id}")

        return BaseUseCaseResponse(ApplyReferralCodeResponse(
            success=True,
            referrer_package_id=package_code(referral_record.referrer_package_id) if referral_record.referrer_package_id else "",
            referred_package_id=package_code(referral_record.referred_package_id) if referral_record.referred_package_id else "",
            referrer_id=str(referral_code.referrer_id),
            premium_until=premium_until,
            premium_days_on_connection=premium_days_on_connection(referral_code),
        ))
        
class ClaimDeferredRewardUseCase(BaseUseCase):
    """Claim a deferred reward"""
    
    async def __execute__(
        self: Self,
        request: ClaimDeferredRewardRequest,
    ) -> BaseUseCaseResponse[ClaimDeferredRewardResponse]:
        
        service = ReferralService()
        reward = await service.claim_single_deferred_reward(request.deferred_reward_id, request.user_id)

        return BaseUseCaseResponse(ClaimDeferredRewardResponse(
            success=True,
            reward_package_id=reward.reward_package_id,
            user_id=str(request.user_id),
            premium_until=reward.access_until,
        ))
    
class GetDeferredRewardsUseCase(BaseUseCase):
    """Get all deferred rewards for a user"""

    async def __execute__(
        self: Self,
        request: GetDeferredRewardsRequest,
    ) -> BaseUseCaseResponse[GetDeferredRewardsResponse]:
        service = ReferralService()
        rewards = await service.get_deferred_reward(request.user_id)
        return BaseUseCaseResponse(GetDeferredRewardsResponse(deferred_rewards=rewards))


class GetInvitedUsersUseCase(BaseUseCase):
    """Get list of completed invited users and deferred rewards"""

    async def __execute__(
        self: Self,
        request: GetInvitedUsersRequest,
    ) -> BaseUseCaseResponse[GetInvitedUsersResponse]:
        service = ReferralService()

        # Get all referral records where user is referrer
        all_records = await service.get_invited_users(request.user_id)

        # Filter only completed referrals
        completed_records = [r for r in all_records if r.status.value == "completed"]

        # Build simple response - only user_id and package_id
        invited_list = [
            InvitedUserInfo(
                user_id=str(record.referred_id),
                package_id=package_code(record.referred_package_id) if record.referred_package_id else "SMALL"
            )
            for record in completed_records
        ]

        # Get deferred rewards (detached rewards)
        deferred_rewards = await service.get_deferred_reward(request.user_id)

        return BaseUseCaseResponse(GetInvitedUsersResponse(
            invited_users=invited_list,
            deferred_rewards=deferred_rewards
        ))

