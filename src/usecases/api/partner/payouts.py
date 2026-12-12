"""Base use case of a partner's payouts: the campaign counted over all time against its payout requests."""
from datetime import datetime

from duality_config.catalog import Partners

from model.partner import Partner, PartnerSale, PayoutBalance, PayoutStatus

from .base import BasePartnerUseCase
from .counting import campaign_stats, payable_at, payable_before
from .models import PartnerOverviewResponse, PartnerPayoutView, PartnerSaleView

# How many of the latest sales and refunds the partner sees.
RECENT_SALES = 20


def occurred(sale: PartnerSale) -> int:
    return sale.occurred_ts


class BasePartnerPayoutUseCase(BasePartnerUseCase):
    """Base class of the use cases that read a partner's balance."""

    @classmethod
    async def overview_of(cls, partner: Partner, terms: Partners, now: datetime) -> PartnerOverviewResponse:
        """
        The partner's campaign counted over all time (as the report counts a period), and what is left of its
        payable share after the payouts paid and requested.
        """
        campaign_id = partner.campaign_id
        sales = await cls.sales_of_campaign(campaign_id)
        cutoff = payable_before(now, terms.payout_delay_days)
        stats = campaign_stats(campaign_id, await cls.promo_entries_of_campaign(campaign_id), sales, terms, cutoff,
                               partner.payout_wallet)
        pending = [sale for sale in sales if sale.occurred_ts >= cutoff.timestamp()]
        payouts = await cls.payouts_of(campaign_id)
        code = await cls.campaign_code(campaign_id)
        balance = PayoutBalance.of(stats.payable_usd, payouts)
        return PartnerOverviewResponse(
            stats=stats,
            paid_usd=balance.paid_usd,
            requested_usd=balance.requested_usd,
            available_usd=balance.available_usd,
            payout_state=balance.state(partner.payout_wallet, terms.minimum_payout_usd),
            open_request=next((payout for payout in payouts if payout.status == PayoutStatus.REQUESTED), None),
            wallet=partner.payout_wallet,
            wallet_outdated=partner.wallet_outdated,
            minimum_payout_usd=terms.minimum_payout_usd,
            payout_delay_days=terms.payout_delay_days,
            payout_within_days=terms.payout_within_days,
            code=code,
            display_name=partner.display_name,
            share_link=cls.share_link_of(code),
            full_share_payments=terms.full_share_payments,
            full_share_percent=terms.full_share_percent,
            later_share_percent=terms.later_share_percent,
            pending_usd=stats.share_usd - stats.payable_usd,
            next_payable_at=payable_at(min(pending, key=occurred).occurred_at, terms.payout_delay_days)
            if pending else None,
            recent_sales=[PartnerSaleView.of(sale)
                          for sale in sorted(sales, key=occurred, reverse=True)[:RECENT_SALES]],
            payouts=[PartnerPayoutView.of(payout, terms.payout_within_days)
                     for payout in sorted(payouts, key=lambda payout: payout.requested_ts, reverse=True)],
            terms_version=terms.terms_version,
            terms_accepted=await cls.has_accepted_terms(partner.user_id, terms.terms_version),
        )
