"""
Use case: the discount a partner's code gives the account that entered it, on its first paid purchase.

The discount is the catalogue's ``partners.followerDiscount``. An account holds it while a purchase now would be
attributed to the partner (``RecordPartnerSaleUseCase``): it entered a partner's code at most
``attributionWindowDays`` ago, has not paid since partners are counted (no ``partner_accounts`` decision), never
paid before either (its Adapty revenue is no more than its voucher redemptions), and is not the partner's own.
"""
import logging
from datetime import UTC, datetime, timedelta
from typing import Self
from uuid import UUID

from duality_config.catalog import FollowerDiscount, InstalledConfig, Partners
from pydantic import Field

from model.partner import attributed_entry, is_first_paid_purchase, usd
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError, BaseUseCaseRequest, BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.subscription.adapty_purchase import adapty_client

from .base import BasePartnerUseCase

logger = logging.getLogger(__name__)


class FollowerDiscountRequest(BaseUseCaseRequest):
    user_id: UUID


class FollowerDiscountResponse(BaseUseCaseResponseData):
    """The account's discount on its first paid purchase; ``active`` false and the rest empty when it has none."""

    active: bool = Field(description="The account's first paid purchase is discounted now")
    percent: int | None = Field(default=None, description="Percent off the first paid purchase")
    expires_at: datetime | None = Field(default=None, description="When the code entry stops counting (UTC)")
    stripe_coupon_id: str | None = Field(default=None, description="The coupon the site's checkout applies")
    app_store_offer_id: str | None = Field(default=None, description="The App Store offer the account is given")
    play_offer_id: str | None = Field(default=None, description="The Google Play developer-determined offer")
    telegram_stars: bool = Field(default=False, description="The Mini App sells the first month at the discount")

    @classmethod
    def none(cls) -> "FollowerDiscountResponse":
        return cls(active=False)

    @classmethod
    def of(cls, discount: FollowerDiscount, expires_at: datetime) -> "FollowerDiscountResponse":
        return cls(active=True, percent=discount.percent, expires_at=expires_at,
                   stripe_coupon_id=discount.stripe_coupon_id, app_store_offer_id=discount.app_store_offer_id,
                   play_offer_id=discount.play_offer_id, telegram_stars=discount.telegram_stars)


class FollowerDiscountUseCase(BasePartnerUseCase):
    """Whether the account holds the discount of a partner's code on its first paid purchase, and on which rails."""

    async def __execute__(
            self: Self,
            request: FollowerDiscountRequest,
    ) -> BaseUseCaseResponse[FollowerDiscountResponse]:
        return BaseUseCaseResponse(await self.follower_discount_of(request.user_id, datetime.now(UTC)))

    @classmethod
    async def follower_discount_of(cls, user_id: UUID, now: datetime) -> FollowerDiscountResponse:
        """The account's discount at ``now``; none when the catalogue gives none or the account does not hold it."""
        terms: Partners = InstalledConfig.partners()
        if terms.follower_discount is None:
            return FollowerDiscountResponse.none()
        if await cls.find_account(user_id) is not None:
            # A paid purchase decided the account's partner already: there is no first purchase left.
            return FollowerDiscountResponse.none()
        window = timedelta(days=terms.attribution_window_days)
        entries = [entry for entry in await cls.promo_entries_of(user_id) if terms.is_partner(entry.campaign_id)]
        entry = attributed_entry(entries, now, window)
        if entry is None or await cls.is_partners_own_account(user_id, entry.campaign_id):
            return FollowerDiscountResponse.none()
        if not await cls.never_paid(user_id):
            return FollowerDiscountResponse.none()
        return FollowerDiscountResponse.of(terms.follower_discount, as_utc(entry.created_at) + window)

    @classmethod
    async def never_paid(cls, user_id: UUID) -> bool:
        """
        The account's Adapty revenue is no more than what nobody paid (``unpaid_revenue_usd``). An account Adapty
        has no profile of never paid; one whose profile cannot be read is taken as paid (no discount).
        """
        client = adapty_client()
        try:
            profile = await client.profile(user_id)
        except ApplicationError as error:
            logger.warning(f"Follower discount of {user_id}: Adapty profile not read ({error.status})")
            return False
        finally:
            await client.close()
        if profile is None:
            return True
        unpaid_revenue = await cls.unpaid_revenue_usd(user_id)
        return is_first_paid_purchase(usd(profile.total_revenue_usd), usd(0), unpaid_revenue)
