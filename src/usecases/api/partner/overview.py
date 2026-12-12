"""Use case: a partner's campaign, earnings and payouts, as the partner sees them (site cabinet, customer bot)."""
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig

from sdk.usecase.use_case import BaseUseCaseResponse

from .models import PartnerOverviewResponse, PartnerAccountRequest
from .payouts import BasePartnerPayoutUseCase


class PartnerOverviewUseCase(BasePartnerPayoutUseCase):
    """The account's partner campaign over all time, its payouts and whether one can be requested now."""

    async def __execute__(
            self: Self,
            request: PartnerAccountRequest,
    ) -> BaseUseCaseResponse[PartnerOverviewResponse]:
        partner = await self.partner_of(request.user_id)
        return BaseUseCaseResponse(await self.overview_of(partner, InstalledConfig.partners(), datetime.now(UTC)))
