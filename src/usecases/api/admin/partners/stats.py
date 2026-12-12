"""Admin use case: per partner (promo campaign), what its accounts paid in a period and the partner's share."""
from collections import defaultdict
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig, Partners

from model.partner import PartnerSale
from model.referral import ReferralRecord
from sdk.datetimes import as_utc
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.counting import campaign_stats, day_start, payable_before
from usecases.api.partner.models import PartnerStatsRequest, PartnerStatsResponse


class PartnerStatsUseCase(BasePartnerUseCase):
    """
    For each partner campaign with a code entry or a sale in the period: the accounts that entered its code, the
    accounts that paid, sales, refunds, net revenue and the partner's share (refunds subtracted), of which the part
    whose month ended at least ``payoutDelayDays`` ago is payable, and the wallet the partner set. Account ids are
    counted, never listed.
    """

    async def __execute__(
            self: Self,
            request: PartnerStatsRequest,
    ) -> BaseUseCaseResponse[PartnerStatsResponse]:
        terms: Partners = InstalledConfig.partners()
        now = datetime.now(UTC)
        start, end = request.period(now.date())
        since, until = day_start(start), day_start(end)
        cutoff = payable_before(now, terms.payout_delay_days)

        entries: dict[str, list[ReferralRecord]] = defaultdict(list)
        for entry in await self.promo_entries():
            if terms.is_partner(entry.campaign_id) and since <= as_utc(entry.created_at) < until:
                entries[entry.campaign_id].append(entry)
        sales: dict[str, list[PartnerSale]] = defaultdict(list)
        for sale in await self.sales_between(int(since.timestamp()), int(until.timestamp())):
            sales[sale.campaign_id].append(sale)

        wallets = {partner.campaign_id: partner.payout_wallet for partner in await self.partners()}
        campaigns = [campaign_stats(campaign_id, entries[campaign_id], sales[campaign_id], terms, cutoff,
                                    wallets.get(campaign_id))
                     for campaign_id in sorted(entries.keys() | sales.keys())]
        return BaseUseCaseResponse(PartnerStatsResponse(
            start=start, end=end, payable_before=cutoff, full_share_payments=terms.full_share_payments,
            full_share_percent=terms.full_share_percent, later_share_percent=terms.later_share_percent,
            minimum_payout_usd=terms.minimum_payout_usd, campaigns=campaigns,
        ))
