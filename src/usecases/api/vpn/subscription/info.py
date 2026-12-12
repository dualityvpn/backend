from datetime import datetime
from typing import Self

from interfaces import UserTrafficInterface
from interfaces.vpn.access_revocation import RevocationResult, UserAccessRevocation
from model.account import UserAccount
from model.payments.telegram_stars import TelegramStarsPayment
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.profile.base import BaseProfileUseCase
from usecases.api.subscription.telegram_stars import payments

from .models import (
    GetSubscriptionInfoRequest,
    PlanInfo,
    RotateSubscriptionRequest,
    RotateSubscriptionResponse,
    SubscriptionInfoResponse,
    UsageInfo,
)
from .token import SubscriptionToken
from .usage import TrafficUsage, traffic_usage


def plan_source(user: UserAccount, stars: TelegramStarsPayment | None) -> str:
    if stars:
        return "telegram_stars"
    if user.tier.is_premium:
        return "store"
    return "free"


def paid_until(user: UserAccount, stars: TelegramStarsPayment | None) -> datetime | None:
    """The end of the paid period: a Stars period's own end, not the tier's renewal grace after it."""
    if not user.tier.is_premium:
        return None
    if stars:
        return stars.access_until
    return user.tier.active_until


class BaseSubscriptionInfoUseCase(BaseProfileUseCase):

    @classmethod
    async def plan(cls, user: UserAccount) -> PlanInfo:
        """The plan, where it comes from, and whether a Telegram Stars subscription renews."""
        stars: TelegramStarsPayment | None = None
        if user.tier.is_premium:
            stars = await payments.stars_subscription_of(user)
        return PlanInfo(
            is_premium=user.tier.is_premium,
            is_lifetime=user.tier.is_life_time,
            access_level_id=user.tier.access_level_id if user.tier.is_premium else None,
            active_until=cls._shift_datetime(paid_until(user, stars)),
            source=plan_source(user, stars),
            will_renew=bool(stars) and stars.will_renew,
        )

    @classmethod
    async def usage(cls, user: UserAccount) -> UsageInfo:
        """The numbers of GET /v1/profile/limits, computed the same way."""
        usage: TrafficUsage = await traffic_usage(user.uuid)
        return UsageInfo(
            current_usage=usage.used,
            max_usage=usage.limit,
            next_reset=usage.next_reset,
            is_suspended=await UserTrafficInterface(user_id=user.uuid).is_suspended() or user.is_suspended,
        )

    async def info(self, user: UserAccount) -> SubscriptionInfoResponse:
        token: str = await SubscriptionToken.ensure(user)
        return SubscriptionInfoResponse(
            user_id=user.uuid,
            plan=await self.plan(user),
            usage=await self.usage(user),
            subscription_url=SubscriptionToken.url(token),
            subscription_url_xray_json=SubscriptionToken.url(token, xray_json=True),
        )


class GetSubscriptionInfoUseCase(BaseSubscriptionInfoUseCase):
    """Plan, expiry, usage and the subscription URL of an account. Creates the URL on first use."""

    async def __execute__(
        self: Self,
        request: GetSubscriptionInfoRequest,
    ) -> BaseUseCaseResponse[SubscriptionInfoResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        return BaseUseCaseResponse(await self.info(user))


class RotateSubscriptionUseCase(BaseSubscriptionInfoUseCase):
    """Replace the subscription URL and revoke the node credentials handed out from the old one."""

    async def __execute__(
        self: Self,
        request: RotateSubscriptionRequest,
    ) -> BaseUseCaseResponse[RotateSubscriptionResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        await SubscriptionToken.rotate(user)
        result: RevocationResult = await UserAccessRevocation(user.uuid).revoke()
        if not result.complete:
            self.logger.warning(
                "subscription rotated, %s credentials not revoked: user_id=%s", result.failed, user.uuid
            )
        info: SubscriptionInfoResponse = await self.info(user)
        return BaseUseCaseResponse(RotateSubscriptionResponse(
            user_id=info.user_id,
            plan=info.plan,
            usage=info.usage,
            subscription_url=info.subscription_url,
            subscription_url_xray_json=info.subscription_url_xray_json,
            credentials_revoked=result.revoked,
            credentials_not_revoked=result.failed,
        ))
