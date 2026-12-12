"""A partner's sales: payments of the accounts attributed to a partner's promo campaign, and refunds of them."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from model.referral import ReferralRecord
from sdk.datetimes import as_utc
from sdk.domain import BaseDomain


# Revenue below this is rounding of Adapty's floats, not a payment.
HALF_CENT = Decimal("0.005")


def usd(amount: float) -> Decimal:
    """An amount of Adapty (a JSON number) as the decimal it was written as."""
    return Decimal(str(amount))


class PartnerSaleKind(Enum):
    SALE = "sale"
    REFUND = "refund"


class SaleRevenue(BaseModel):
    """What a transaction brought, in USD, as Adapty reports it."""

    price_usd: Decimal = Field(description="Charged, before the store's cut")
    proceeds_usd: Decimal = Field(description="After the store's cut")
    net_revenue_usd: Decimal = Field(description="After the store's cut and taxes")

    def negated(self) -> "SaleRevenue":
        """The same amounts taken back: what a refund of the transaction records."""
        return SaleRevenue(price_usd=-self.price_usd, proceeds_usd=-self.proceeds_usd,
                           net_revenue_usd=-self.net_revenue_usd)


class PartnerSale(BaseDomain):
    """
    One payment of a partner's account: a SALE when it was paid, a REFUND (the sale's amounts and share, negative)
    when it was refunded. One of each kind per store transaction id.
    """

    @classmethod
    def identity(cls) -> str:
        return "partner_sales"

    uuid: UUID = Field(default_factory=uuid4)
    campaign_id: str = Field(description="The promo campaign (the partner) the sale is attributed to")
    user_id: UUID = Field(description="The account that bought")
    kind: PartnerSaleKind
    event_id: str = Field(description="Adapty profile_event_id of the webhook that recorded it")
    event_type: str = Field(description="Adapty event type of that webhook")
    store: str
    vendor_product_id: str
    transaction_id: str
    original_transaction_id: str
    revenue: SaleRevenue
    payment_number: int | None = Field(description="The account's payment of the campaign this is, 1 for its first; "
                                                   "None for a payment without net revenue, which takes no number")
    share_percent: float = Field(description="Percent of net_revenue_usd owed to the partner for this payment")
    share_usd: Decimal = Field(description="What is owed to the partner for this payment, to the cent")
    occurred_at: datetime = Field(description="When Adapty registered the purchase or the refund")
    # occurred_at as Unix time, for the range query of a report period.
    occurred_ts: int
    referral_record_id: UUID = Field(description="The code entry the account is attributed by")
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def attributed_entry(entries: list[ReferralRecord], first_paid_at: datetime,
                     window: timedelta) -> ReferralRecord | None:
    """
    The partner code entry an account is attributed by: of its ``entries``, the latest one made at or before its
    first paid purchase and at most ``window`` before it. None when there is none.
    """
    eligible = [entry for entry in entries
                if timedelta(0) <= first_paid_at - as_utc(entry.created_at) <= window]
    return max(eligible, key=lambda entry: as_utc(entry.created_at), default=None)


def is_first_paid_purchase(profile_revenue_usd: Decimal, price_usd: Decimal, voucher_revenue_usd: Decimal) -> bool:
    """
    A payment is the account's first paid purchase ever when its Adapty profile's revenue, read after the payment
    was recorded, is not more than that payment's price and the nominal price of its voucher redemptions (within
    half a cent). Gross or net, the payment alone stays within its price; an earlier payment goes beyond it.
    """
    return profile_revenue_usd - price_usd - voucher_revenue_usd < HALF_CENT
