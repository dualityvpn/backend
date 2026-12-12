"""How a partner campaign's code entries and sales are counted: one function for the report and for the partner."""
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from duality_config.catalog import Partners

from model.partner import PartnerSale, PartnerSaleKind
from model.referral import ReferralRecord
from sdk.datetimes import as_utc

from .models import CampaignStats, next_month


def day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def payable_before(now: datetime, payout_delay_days: int) -> datetime:
    """
    Entries before this moment are payable: their month ended at least ``payout_delay_days`` ago. A month ends when
    the next one starts, so that is the start of the month ``payout_delay_days`` before ``now``.
    """
    return day_start((now - timedelta(days=payout_delay_days)).date().replace(day=1))


def payable_at(occurred_at: datetime, payout_delay_days: int) -> datetime:
    """When an entry of ``occurred_at`` becomes payable: ``payout_delay_days`` after the end of its month (UTC)."""
    month_end = day_start(next_month(as_utc(occurred_at).date().replace(day=1)))
    return month_end + timedelta(days=payout_delay_days)


def campaign_stats(campaign_id: str, entries: list[ReferralRecord], sales: list[PartnerSale], terms: Partners,
                   cutoff: datetime, payout_wallet: str | None) -> CampaignStats:
    """
    The campaign's code ``entries`` and ``sales`` (with refunds) counted: accounts, payments, net revenue, the
    partner's share and the part of it before ``cutoff`` that is payable.
    """
    payable = sum((sale.share_usd for sale in sales if sale.occurred_ts < cutoff.timestamp()), Decimal(0))
    # A payment without net revenue (and its refund) is kept for the record; it is no sale and no payer.
    paid = [sale for sale in sales if sale.payment_number is not None]
    return CampaignStats(
        campaign_id=campaign_id,
        accounts_entered=len({entry.referred_id for entry in entries}),
        paying_accounts=len({sale.user_id for sale in paid if sale.kind == PartnerSaleKind.SALE}),
        sales=sum(1 for sale in paid if sale.kind == PartnerSaleKind.SALE),
        refunds=sum(1 for sale in paid if sale.kind == PartnerSaleKind.REFUND),
        net_revenue_usd=sum((sale.revenue.net_revenue_usd for sale in sales), Decimal(0)),
        share_usd=sum((sale.share_usd for sale in sales), Decimal(0)),
        payable_usd=payable,
        payout_due=payable >= Decimal(str(terms.minimum_payout_usd)),
        payout_wallet=payout_wallet,
    )
