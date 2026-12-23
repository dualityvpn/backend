"""
Use case: the referrer's reward of a person's referral code, earned by the first paid purchase of the account that
entered it (an Adapty purchase webhook: subscription_started, trial_converted or non_subscription_purchase).
"""
from typing import Self
from uuid import UUID

from duality_config.catalog import InstalledConfig, ReferralPremium, Store
from pydantic import Field

from model.referral.deferred_reward import DeferredReferrerReward, DeferredRewardStatus
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.partner.models import PartnerEventKind, RecordPartnerSaleRequest
from usecases.api.partner.premium_trial import PeriodRegistration
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase

from .base import BaseReferralUseCase
from .exceptions import RewardUnavailableForUnlimitedTraffic, RewardUnavailableWhileSubscribed
from .service import ReferralService


class RewardReferrerResponse(BaseUseCaseResponseData):
    reward_id: UUID | None = Field(default=None, description="The reward the purchase settled; None: none awaited it")
    status: DeferredRewardStatus | None = Field(default=None, description="What the reward is now: claimed (given), "
                                                                          "pending (given when the referrer's "
                                                                          "subscription ends), expired or refused")


class RewardReferrerUseCase(BaseReferralUseCase):
    """
    The reward awaiting the payer's first paid purchase (``ReferralService.store_awaiting_reward``) is earned by a
    production purchase in a store that takes money (not the voucher store of free periods) that is the account's
    first paid purchase ever (``RecordPartnerSaleUseCase.first_paid_purchase``); an account that had paid before it
    entered the code earns its referrer nothing, and neither does the referrer's own account
    (``ReferralService.is_referrers_own_account``): its reward is refused. A renewal is never a purchase here. At most
    ``referral.referrerRewardsPerYear`` rewards are earned by one referrer in a calendar year (UTC) of the purchase;
    one beyond expires. An earned reward is given at once (``give_referrer_reward``) unless the referrer holds a
    subscription (or unlimited traffic, for a package reward): then it stays pending and is claimed when that ends
    (``POST /v1/referral/deferred_rewards/{id}/claim``). Settled in one step: a retried webhook settles
    nothing more.
    """

    def __init__(self, register: PeriodRegistration | None = None):
        """
        Args:
            register: how the premium reaches Adapty; ``register_custom_store_period`` by default
        """
        self.service = ReferralService(register=register)

    async def __execute__(
            self: Self,
            request: RecordPartnerSaleRequest,
    ) -> BaseUseCaseResponse[RewardReferrerResponse]:
        if not request.production or request.store == Store.VOUCHER.value or request.kind != PartnerEventKind.PURCHASE:
            return BaseUseCaseResponse(RewardReferrerResponse())
        reward: DeferredReferrerReward | None = await self.find_awaiting_reward(request.user_id)
        if reward is None:
            return BaseUseCaseResponse(RewardReferrerResponse())
        if await self.service.is_referrers_own_account(reward.referrer_id, request.user_id):
            await self.service.refuse_own_account_entry(reward.referral_record_id, request.user_id)
            return BaseUseCaseResponse(RewardReferrerResponse(reward_id=reward.uuid,
                                                              status=DeferredRewardStatus.REFUSED))

        status = DeferredRewardStatus.PENDING
        if not await RecordPartnerSaleUseCase.first_paid_purchase(request):
            status = DeferredRewardStatus.EXPIRED
        elif await self.over_yearly_cap(reward.referrer_id, request.occurred_at.year):
            status = DeferredRewardStatus.EXPIRED
        earned = await self.settle_reward(reward, DeferredRewardStatus.AWAITING_PAYMENT, reward.model_copy(update={
            "status": status, "earned_at": request.occurred_at, "earned_year": request.occurred_at.year,
        }), ("status", "earned_at", "earned_year"))
        if earned is None:
            # A concurrent webhook of the account settled it.
            return BaseUseCaseResponse(RewardReferrerResponse())
        await self.complete_entry(earned)
        if earned.status == DeferredRewardStatus.PENDING:
            try:
                earned = await self.service.give_referrer_reward(earned)
            except (RewardUnavailableWhileSubscribed, RewardUnavailableForUnlimitedTraffic):
                self.logger.info("referrer reward %s of %s pending: a subscription runs", earned.uuid,
                                 earned.referrer_id)
        self.logger.info("referrer reward %s of %s %s by a purchase of %s", earned.uuid, earned.referrer_id,
                         earned.status.value, request.user_id)
        return BaseUseCaseResponse(RewardReferrerResponse(reward_id=earned.uuid, status=earned.status))

    async def over_yearly_cap(self, referrer_id: UUID, year: int) -> bool:
        """The referrer earned ``referral.referrerRewardsPerYear`` rewards in ``year`` already (no cap without it)."""
        premium: ReferralPremium | None = InstalledConfig.referral().premium
        if premium is None:
            return False
        return await self.count_earned_rewards(referrer_id, year) >= premium.referrer_rewards_per_year

    async def complete_entry(self, reward: DeferredReferrerReward) -> None:
        """The code entry of the reward is completed: the referred account paid (the referrer's invited users)."""
        record = await self.find_referral_record_by_uuid(reward.referral_record_id)
        if record is not None:
            record.mark_completed()
            await self.update_referral_record(record)
