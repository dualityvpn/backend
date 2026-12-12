"""Requests and responses of the partner use cases."""
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from model.partner import (PartnerPayout, PartnerSale, PartnerSaleKind, PayoutFlag, PayoutState, PayoutStatus,
                           SaleRevenue, TermsChannel)
from model.voucher import VoucherStatus
from sdk.usecase import BaseUseCaseRequest, BaseUseCaseResponseData


def next_month(first_day: date) -> date:
    return date(first_day.year + first_day.month // 12, first_day.month % 12 + 1, 1)


def previous_month(first_day: date) -> date:
    return date(first_day.year - (first_day.month == 1), (first_day.month - 2) % 12 + 1, 1)


class PartnerEventKind(Enum):
    """What a payment or refund webhook is to a partner."""

    PURCHASE = "purchase"  # a new payment: a subscription started, a trial converted, a pack
    RENEWAL = "renewal"  # a payment of a subscription the account already had
    REFUND = "refund"


class RecordPartnerSaleRequest(BaseUseCaseRequest):
    """A purchase or refund webhook of Adapty, as a partner sale is recorded from it."""

    user_id: UUID
    kind: PartnerEventKind
    production: bool = Field(description="Adapty's environment is Production (not Sandbox)")
    event_id: str
    event_type: str
    store: str
    vendor_product_id: str
    transaction_id: str
    original_transaction_id: str
    occurred_at: datetime
    revenue: SaleRevenue | None = Field(description="What the transaction brought; None when the event has no amounts")


class RecordPartnerSaleResponse(BaseUseCaseResponseData):
    campaign_id: str | None = Field(default=None, description="The partner the entry is recorded for; None: none")
    entry_id: UUID | None = None


class PartnerStatsRequest(BaseUseCaseRequest):
    """A report period: [start, end), whole days in UTC. Neither given: the last full calendar month."""

    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def whole_period(self) -> Self:
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end are given together")
        if self.start is not None and self.end <= self.start:
            raise ValueError("end is after start")
        return self

    @classmethod
    def of_month(cls, month: str) -> "PartnerStatsRequest":
        """The calendar month ``YYYY-MM``. ValueError when it is not one."""
        start = datetime.strptime(month, "%Y-%m").date()
        return cls(start=start, end=next_month(start))

    def period(self, today: date) -> tuple[date, date]:
        """[start, end) as given, or the last full calendar month before ``today``."""
        if self.start is not None:
            return self.start, self.end
        end = today.replace(day=1)
        return previous_month(end), end


class CampaignStats(BaseUseCaseResponseData):
    campaign_id: str
    accounts_entered: int = Field(description="Accounts that entered the campaign's code in the period")
    paying_accounts: int = Field(description="Accounts with a sale of the campaign in the period")
    sales: int = Field(description="Payments with net revenue in the period")
    refunds: int = Field(description="Refunds of those in the period")
    net_revenue_usd: Decimal = Field(description="Net revenue of the sales less the refunds of the period")
    share_usd: Decimal = Field(description="The partner's share of the sales less the refunds of the period")
    payable_usd: Decimal = Field(description="The share of the entries whose month ended at least payoutDelayDays "
                                             "ago")
    payout_due: bool = Field(description="payable_usd reaches minimumPayoutUsd")
    payout_wallet: str | None = Field(default=None, description="The USDC (Polygon PoS) wallet the partner "
                                                                    "set; None: none")


class PartnerStatsResponse(BaseUseCaseResponseData):
    start: date
    end: date
    payable_before: datetime = Field(description="Entries before this moment are payable: their month ended at "
                                                 "least payoutDelayDays ago")
    full_share_payments: int
    full_share_percent: float
    later_share_percent: float
    minimum_payout_usd: float
    campaigns: list[CampaignStats]


# ==================== The partner: the site's cabinet and the customer bot ====================

class PartnerAccountRequest(BaseUseCaseRequest):
    """What a partner does, by his account (signed in on the site, in the apps or in the customer bot)."""

    user_id: UUID


class AcceptPartnerInviteRequest(PartnerAccountRequest):
    telegram_id: int = Field(description="The Telegram account that opened the invite in the customer bot")
    token: str = Field(description="The token of the invite link")
    language_code: str | None = None


class PartnerSaleView(BaseUseCaseResponseData):
    """A sale or refund of the partner's campaign as the partner sees it: no account, no transaction."""

    occurred_at: datetime
    kind: PartnerSaleKind
    payment_number: int | None = Field(description="The customer's payment this is, 1 for the first; None: a payment "
                                                   "without revenue")
    share_percent: float
    share_usd: Decimal = Field(description="The partner's share; negative for a refund")
    net_revenue_usd: Decimal

    @classmethod
    def of(cls, sale: PartnerSale) -> "PartnerSaleView":
        return cls(occurred_at=sale.occurred_at, kind=sale.kind, payment_number=sale.payment_number,
                   share_percent=sale.share_percent, share_usd=sale.share_usd,
                   net_revenue_usd=sale.revenue.net_revenue_usd)


class PartnerPayoutView(BaseUseCaseResponseData):
    """A payout request as the partner sees it: no operator."""

    uuid: UUID
    amount_usd: Decimal
    wallet: str
    status: PayoutStatus
    requested_at: datetime
    due_by: datetime = Field(description="The day it is paid by: payoutWithinDays after the request")
    decided_at: datetime | None
    tx_hash: str | None = Field(description="The Polygon transaction of a paid payout")
    reason: str | None = Field(description="Why it was rejected")

    @classmethod
    def of(cls, payout: PartnerPayout, payout_within_days: int) -> "PartnerPayoutView":
        return cls(uuid=payout.uuid, amount_usd=payout.amount_usd, wallet=payout.wallet, status=payout.status,
                   requested_at=payout.requested_at, due_by=payout.due_by(payout_within_days),
                   decided_at=payout.decided_at, tx_hash=payout.tx_hash, reason=payout.reason)


class AcceptPartnerInviteResponse(BaseUseCaseResponseData):
    campaign_id: str


class PartnerOverviewResponse(BaseUseCaseResponseData):
    """The partner's campaign counted over all time, and its payouts."""

    stats: CampaignStats
    paid_usd: Decimal
    requested_usd: Decimal
    available_usd: Decimal = Field(description="Payable, less paid and requested: what can be requested now")
    payout_state: PayoutState
    open_request: PartnerPayout | None
    wallet: str | None = Field(description="The USDC (Polygon PoS) address payouts go to; None: none set")
    wallet_outdated: bool = Field(default=False, description="The partner's saved address is a TRC-20 one from "
                                                             "the USDT payouts: it is never paid to, and wallet is "
                                                             "None until he sets a USDC address")
    minimum_payout_usd: float
    payout_delay_days: int
    payout_within_days: int
    code: str | None = Field(default=None, description="The campaign's first promo code; None: it has none")
    display_name: str | None = Field(default=None, description="The name the follower page shows; None: none")
    share_link: str | None = Field(default=None, description="The site's /r/<code> page of that code")
    full_share_payments: int = Field(description="How many first payments of a customer are shared at "
                                                 "full_share_percent")
    full_share_percent: float
    later_share_percent: float = Field(description="The share of every later payment, renewals included")
    pending_usd: Decimal = Field(description="The share earned but not payable yet")
    next_payable_at: datetime | None = Field(description="When the oldest share not payable yet becomes payable; "
                                                         "None: nothing is pending")
    recent_sales: list[PartnerSaleView] = Field(description="The latest sales and refunds, newest first")
    payouts: list[PartnerPayoutView] = Field(description="Every payout request, newest first")
    terms_version: str | None = Field(default=None, description="The current Partner Terms version (the "
                                                                "catalogue's partners.termsVersion); None: no "
                                                                "acceptance is asked")
    terms_accepted: bool = Field(default=True, description="The account accepted terms_version (true when none "
                                                           "is asked); false: the cabinet asks him to")


class PartnerTermsConsent(BaseModel):
    """The partner's confirmation of a version of the Partner Terms, and where it came from."""

    version: str = Field(description="The version the partner accepted, e.g. \"1.0\"")
    channel: TermsChannel
    client_ip: str | None = Field(default=None, description="The address of the request (web)")
    user_agent: str | None = Field(default=None, description="The User-Agent header of the request (web)")


class SignUpPartnerRequest(PartnerAccountRequest):
    username: str | None = Field(default=None, description="A Telegram username tried as the code (customer bot "
                                                           "only); None: a random code")
    language_code: str | None = None
    terms: PartnerTermsConsent | None = Field(default=None, description="The Partner Terms the account accepts; "
                                                                        "required to make a partner when the "
                                                                        "catalogue names a version")


class AcceptPartnerTermsRequest(PartnerAccountRequest):
    terms: PartnerTermsConsent


class AcceptPartnerTermsResponse(BaseUseCaseResponseData):
    campaign_id: str
    terms_version: str
    accepted_at: datetime


class SignUpPartnerResponse(BaseUseCaseResponseData):
    campaign_id: str
    code: str | None = Field(description="The code the partner shares; None for a campaign without a promo code")
    share_link: str | None = Field(description="The site's /r/<code> page of the code")
    created: bool = Field(description="False: the sender was a partner already, nothing was made")


class SetPartnerWalletRequest(PartnerAccountRequest):
    wallet: str


class SetPartnerWalletResponse(BaseUseCaseResponseData):
    campaign_id: str
    wallet: str
    changed: bool = Field(description="False: it was the partner's wallet already")


class SetPartnerDisplayNameRequest(PartnerAccountRequest):
    display_name: str | None = Field(description="The name to show; None or blank clears it")


class SetPartnerDisplayNameResponse(BaseUseCaseResponseData):
    campaign_id: str
    display_name: str | None
    changed: bool = Field(description="False: it was the partner's display name already")


class PartnerPublicRequest(BaseUseCaseRequest):
    """A code as a follower's link carries it: any text, checked by the use case."""

    code: str


class PartnerPublicResponse(BaseUseCaseResponseData):
    """What the follower page may show of the code's partner; the same for a code that is no partner's."""

    display_name: str | None = Field(default=None, description="The partner's display name; None: no partner's "
                                                               "code, or a partner without one")
    premium_trial_days: int | None = Field(default=None, description="Days of Premium free a partner's code gives an "
                                                                    "account, once; None: the catalogue gives none")


class CreatePartnerLinkRequest(PartnerAccountRequest):
    name: str = Field(description="What the partner calls the placement, such as \"YouTube video 12 Dec\"")


class PartnerLinkRequest(PartnerAccountRequest):
    slug: str


class PartnerLinkView(BaseUseCaseResponseData):
    """A tracked link as the partner sees it: its page, its start parameter and what came through it."""

    slug: str
    name: str
    url: str = Field(description="Its page on the site, /r/<CODE>/<slug>")
    start_param: str = Field(description="The customer bot's start parameter its page's Telegram button carries")
    created_at: datetime
    clicks: int = Field(description="Visits of its page counted")
    entries: int = Field(description="Accounts that entered the code through its page's Telegram button")
    paying_accounts: int = Field(description="Of those, the accounts with a payment shared with the partner")


class UnattributedCounts(BaseUseCaseResponseData):
    """What came by the code and through no link: codes typed in the apps, the plain /r/<CODE> page."""

    entries: int
    paying_accounts: int


class PartnerLinksResponse(BaseUseCaseResponseData):
    links: list[PartnerLinkView] = Field(description="The active links, newest first")
    unattributed: UnattributedCounts
    max_links: int = Field(description="How many active links a partner can have")


class ArchivePartnerLinkResponse(BaseUseCaseResponseData):
    slug: str
    archived_at: datetime


class PartnerLinkClickRequest(BaseUseCaseRequest):
    """A visit of a link page as the site reports it: any text, checked by the use case."""

    code: str
    slug: str


class PartnerLinkClickResponse(BaseUseCaseResponseData):
    """The same empty answer whether or not the click was counted, so it tells nobody which links exist."""


class PartnerLinkStartRequest(BaseUseCaseRequest):
    start_param: str = Field(description="The customer bot's /start parameter")


class PartnerLinkStartResponse(BaseUseCaseResponseData):
    code: str = Field(description="The code to enter for the account, as the parameter carries it")
    campaign_id: str
    link_id: UUID


class RecordPartnerLinkEntryRequest(BaseUseCaseRequest):
    link_id: UUID
    campaign_id: str
    user_id: UUID


class RecordPartnerLinkEntryResponse(BaseUseCaseResponseData):
    recorded: bool = Field(description="False: the account had come through a link of the campaign already")


class RequestPartnerPayoutResponse(BaseUseCaseResponseData):
    payout: PartnerPayout
    payout_within_days: int


# ==================== Operators ====================

class CreatePartnerInviteRequest(BaseUseCaseRequest):
    campaign_id: str
    operator: str = Field(description="Telegram username of the operator")


class CreatePartnerInviteResponse(BaseUseCaseResponseData):
    campaign_id: str
    link: str = Field(description="The customer bot's deep link; single use")
    expires_at: datetime


class OpenPayout(BaseUseCaseResponseData):
    payout: PartnerPayout
    due_by: datetime
    overdue: bool
    flags: list[PayoutFlag] = Field(default_factory=list, description="What to check before paying it")


class OpenPayoutsRequest(BaseUseCaseRequest):
    pass


class OpenPayoutsResponse(BaseUseCaseResponseData):
    payout_within_days: int
    payouts: list[OpenPayout]


class MarkPayoutPaidRequest(BaseUseCaseRequest):
    payout_id: UUID
    tx_hash: str
    operator: str


class RejectPayoutRequest(BaseUseCaseRequest):
    payout_id: UUID
    reason: str = Field(min_length=1)
    operator: str


class DecidedPayoutResponse(BaseUseCaseResponseData):
    payout: PartnerPayout
    partner_notified: bool = Field(description="The partner was told in the customer bot")


class PartnerKeyView(BaseUseCaseResponseData):
    """A voucher key an operator gave the partner, as the cabinet shows it: no account of whoever redeemed it."""

    key: str = Field(description="XXXX-XXXX-XXXX-XXXX")
    product_id: str = Field(description="Config product id of the subscription the key gives")
    access_level: str | None = Field(description="The access level it gives; None: the product left the catalogue")
    period_months: int | None = Field(description="The months it gives; None: the product left the catalogue")
    status: VoucherStatus
    redeemed_at: datetime | None = Field(description="When it was redeemed; None: not redeemed")
    given_at: datetime | None = Field(description="When the operator gave the partner its batch")


class PartnerKeysResponse(BaseUseCaseResponseData):
    keys: list[PartnerKeyView] = Field(description="Active keys first, then redeemed (latest first), then revoked")
