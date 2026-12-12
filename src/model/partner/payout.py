"""A partner's payout requests, and the balance they leave of the payable share."""
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from sdk.datetimes import as_utc
from sdk.domain import BaseDomain


class PayoutStatus(Enum):
    REQUESTED = "requested"  # open: the partner asked, no operator acted yet
    PAID = "paid"
    REJECTED = "rejected"


class PartnerPayout(BaseDomain):
    """
    A payout a partner requested: the amount, the wallet it goes to as it was then, and what an operator did. At
    most one open (REQUESTED) per campaign.
    """

    @classmethod
    def identity(cls) -> str:
        return "partner_payouts"

    uuid: UUID = Field(default_factory=uuid4)
    campaign_id: str
    amount_usd: Decimal
    wallet: str = Field(description="The partner's wallet when the payout was requested")
    status: PayoutStatus = PayoutStatus.REQUESTED
    requested_at: datetime
    requested_ts: int
    decided_by: str | None = Field(default=None, description="Telegram username of the operator who paid or rejected")
    decided_at: datetime | None = None
    tx_hash: str | None = Field(default=None, description="The Polygon transaction of a paid payout")
    reason: str | None = Field(default=None, description="Why it was rejected")

    def due_by(self, payout_within_days: int) -> datetime:
        """The payout is paid by then."""
        return as_utc(self.requested_at) + timedelta(days=payout_within_days)

    def is_overdue(self, now: datetime, payout_within_days: int) -> bool:
        return self.status == PayoutStatus.REQUESTED and now > self.due_by(payout_within_days)


class PayoutState(Enum):
    """Whether a partner can request a payout now, and why not."""

    REQUESTED = "requested"  # a request is open
    NO_WALLET = "no_wallet"  # the partner has set no wallet
    BELOW_MINIMUM = "below_minimum"  # the available balance is below minimumPayoutUsd
    AVAILABLE = "available"


class PayoutBalance(BaseModel):
    """The payable share of a campaign against its payouts: what was paid, what is requested, what is left."""

    payable_usd: Decimal = Field(description="The campaign's payable share, refunds subtracted")
    paid_usd: Decimal
    requested_usd: Decimal = Field(description="The open request")

    @property
    def available_usd(self) -> Decimal:
        """What the partner can request now: payable, less paid and requested. A rejected request is back in it."""
        return self.payable_usd - self.paid_usd - self.requested_usd

    @classmethod
    def of(cls, payable_usd: Decimal, payouts: list[PartnerPayout]) -> "PayoutBalance":
        def total(status: PayoutStatus) -> Decimal:
            return sum((payout.amount_usd for payout in payouts if payout.status == status), Decimal(0))
        return cls(payable_usd=payable_usd, paid_usd=total(PayoutStatus.PAID),
                   requested_usd=total(PayoutStatus.REQUESTED))

    def state(self, wallet: str | None, minimum_payout_usd: float) -> PayoutState:
        if self.requested_usd > 0:
            return PayoutState.REQUESTED
        if wallet is None:
            return PayoutState.NO_WALLET
        if self.available_usd < Decimal(str(minimum_payout_usd)) or self.available_usd <= 0:
            return PayoutState.BELOW_MINIMUM
        return PayoutState.AVAILABLE
