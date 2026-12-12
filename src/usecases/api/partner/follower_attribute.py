"""
Use case: the follower discount on the account's Adapty profile, as the custom attribute an Adapty audience shows the
follower paywall by (docs/PARTNERS.md, "In the apps: the Adapty attribute").

The attribute holds what ``FollowerDiscountUseCase`` answers now: the percent while the account holds the discount,
nothing otherwise. It is written in the background (``tasks.adapty.follower_attribute``) when a partner's code is
entered, when the account's first paid purchase is attributed, and just after the window ends.
"""
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol, Self
from uuid import UUID

from duality_config.catalog import InstalledConfig
from pydantic import Field

from adapters.adapty.models import CustomAttributeValue, UpdateProfileRequest
from sdk.usecase import ApplicationError, BaseUseCase, BaseUseCaseRequest, BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.subscription.adapty_purchase import adapty_client

from .follower_discount import FollowerDiscountResponse, FollowerDiscountUseCase

logger = logging.getLogger(__name__)

# The Adapty custom attribute (a number: the percent) an audience's segment filters on.
FOLLOWER_ATTRIBUTE = "partner_follower_discount"
# The window includes its last instant (attributed_entry), so the run that removes the attribute comes just after it.
AFTER_WINDOW = timedelta(seconds=1)
# How long a code entry or a webhook may wait for the job to be queued (a Redis round trip).
SCHEDULE_TIMEOUT_SECONDS = 2.0


def follower_attribute_enabled() -> bool:
    """user-api can write to Adapty (it has the server API key)."""
    return bool(Settings.ADAPTY_SECRET_KEY)


def follower_attribute_request(discount: FollowerDiscountResponse) -> UpdateProfileRequest:
    """The attribute write that makes the profile say ``discount``: its percent, or null (removed)."""
    percent: float | None = float(discount.percent) if discount.active and discount.percent is not None else None
    return UpdateProfileRequest(custom_attributes=[CustomAttributeValue(key=FOLLOWER_ATTRIBUTE, value=percent)])


class RecheckScheduler(Protocol):
    """Queues a run of the sync for an account at a moment."""

    async def __call__(self, user_id: UUID, at: datetime) -> None:
        ...


class SyncFollowerAttributeRequest(BaseUseCaseRequest):
    user_id: UUID


class SyncFollowerAttributeResponse(BaseUseCaseResponseData):
    percent: int | None = Field(default=None, description="What the attribute holds now; None: it is removed")
    recheck_at: datetime | None = Field(default=None, description="When the next run is queued; None: none")


class SyncFollowerAttributeUseCase(BaseUseCase):
    """Write the account's follower discount to its Adapty profile as ``FollowerDiscountUseCase`` answers it now."""

    def __init__(self, recheck: RecheckScheduler):
        """
        Args:
            recheck: queues the run that removes the attribute when the window ends
        """
        self.recheck: RecheckScheduler = recheck

    async def __execute__(
            self: Self,
            request: SyncFollowerAttributeRequest,
    ) -> BaseUseCaseResponse[SyncFollowerAttributeResponse]:
        discount = await FollowerDiscountUseCase.follower_discount_of(request.user_id, datetime.now(UTC))
        recheck_at: datetime | None = None
        if discount.active:
            # Queued before the attribute is set: a set attribute always has its removal coming.
            recheck_at = discount.expires_at + AFTER_WINDOW
            await self.recheck(request.user_id, recheck_at)
        await self.write(request.user_id, follower_attribute_request(discount), create_profile=discount.active)
        return BaseUseCaseResponse(SyncFollowerAttributeResponse(percent=discount.percent, recheck_at=recheck_at))

    @classmethod
    async def write(cls, user_id: UUID, attributes: UpdateProfileRequest, create_profile: bool) -> None:
        """
        Write ``attributes`` to the account's profile.

        Args:
            user_id: The account
            attributes: What to write
            create_profile: An account Adapty has no profile of gets one, then the write (a value is set);
                otherwise there is nothing to write to (a value is removed)

        Raises:
            ApplicationError: Adapty refused or could not be reached
        """
        client = adapty_client()
        try:
            if await client.update_profile(user_id, attributes) or not create_profile:
                return
            await client.create_profile(user_id)
            if not await client.update_profile(user_id, attributes):
                raise ApplicationError(status=502, message="Adapty has no profile right after creating it",
                                       error_source="adapty")
        finally:
            await client.close()


async def request_follower_attribute_sync(user_id: UUID) -> None:
    """
    Queue a write of the account's follower attribute, now. Best effort: it never raises, so neither a code entry nor
    a webhook fails or waits long for it. Nothing is queued when the catalogue gives no follower discount or user-api
    cannot write to Adapty.
    """
    try:
        if InstalledConfig.partners().follower_discount is None or not follower_attribute_enabled():
            return
        from tasks.adapty.follower_attribute import SyncFollowerAttributeEvent
        await asyncio.wait_for(SyncFollowerAttributeEvent.raise_background(user_id), timeout=SCHEDULE_TIMEOUT_SECONDS)
    except Exception as e:  # noqa
        logger.warning(f"Follower attribute of {user_id}: not queued ({type(e).__name__})")
