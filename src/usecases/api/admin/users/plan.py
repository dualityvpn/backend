from datetime import UTC, datetime, timedelta
from typing import Self
from uuid import UUID

from pydantic import Field

from model.account.account import ProfileTier, UserAccount
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from duality_config.catalog import InstalledConfig
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from usecases.api.subscription.adapty_v2.handlers.package_handler import PackageHandler
from usecases.api.subscription.adapty_v2.handlers.tier_handler import TierHandler
from usecases.storage.shortcuts import get_user_storage


class GrantUserPlanRequest(BaseUseCaseRequest):
    user_id: UUID
    access_level: str = Field(description="A paid access level of the config's plans")
    days: int = Field(gt=0, le=3660)


class RevokeUserPlanRequest(BaseUseCaseRequest):
    user_id: UUID


class UserPlanResponse(BaseUseCaseResponseData):
    tier: str
    access_level_id: str | None
    active_until: datetime | None


async def _active_user(user_id: UUID) -> UserAccount:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"uuid": str(user_id), "is_active": True}))
    user: UserAccount | None = await get_user_storage().get_single(spec=spec)
    if not user:
        raise ApplicationError(status=404, message="User not found")
    return user


def _plan_of(user: UserAccount) -> UserPlanResponse:
    return UserPlanResponse(
        tier=user.tier.tier.name,
        access_level_id=user.tier.access_level_id,
        active_until=user.tier.active_until,
    )


class GrantUserPlanUseCase(BaseUseCase):
    """Give a user a paid plan by hand, the way an activated subscription does: the subscription
    tier with an end date and unlimited traffic.

    For a deployment with no payment provider, and for support. Where Adapty is connected it stays
    the source of truth: its next event for the user overwrites what is set here. A LIFETIME user
    is left as is (``TierHandler``).
    """

    async def __execute__(
            self: Self,
            request: GrantUserPlanRequest,
    ) -> BaseUseCaseResponse[UserPlanResponse]:
        if not InstalledConfig.access_levels().is_paid(request.access_level):
            raise ApplicationError(status=400, message="Unknown access level")
        user = await _active_user(request.user_id)
        await TierHandler.set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=datetime.now(UTC) + timedelta(days=request.days),
            access_level_id=request.access_level,
        )
        await PackageHandler(user.uuid).set_unlimited()
        return BaseUseCaseResponse(_plan_of(user))


class RevokeUserPlanUseCase(BaseUseCase):
    """Take a hand-given plan back: the free tier and the default traffic package, as an expired
    subscription does. A LIFETIME user is left as is."""

    async def __execute__(
            self: Self,
            request: RevokeUserPlanRequest,
    ) -> BaseUseCaseResponse[UserPlanResponse]:
        user = await _active_user(request.user_id)
        _, tier_after = await TierHandler.downgrade_user(user)
        if tier_after == ProfileTier.FREE:
            await PackageHandler(user.uuid).reset_to_default()
        return BaseUseCaseResponse(_plan_of(user))
