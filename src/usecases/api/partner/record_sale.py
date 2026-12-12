"""Use case: record a partner's sale, or its refund, from an Adapty payment or refund webhook."""
import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Self

from duality_config.catalog import InstalledConfig, Partners, Store

from model.partner import PartnerAccount, PartnerSale, PartnerSaleKind, attributed_entry, is_first_paid_purchase, usd
from sdk.usecase.use_case import ApplicationError, BaseUseCaseResponse
from usecases.api.subscription.adapty_purchase import adapty_client

from .base import BasePartnerUseCase
from .follower_attribute import request_follower_attribute_sync
from .models import PartnerEventKind, RecordPartnerSaleRequest, RecordPartnerSaleResponse

CENT = Decimal("0.01")

logger = logging.getLogger(__name__)


class RecordPartnerSaleUseCase(BasePartnerUseCase):
    """
    An account belongs to the partner whose code (a ``campaignPrefix`` campaign) it entered last at most
    ``attributionWindowDays`` before its first paid purchase ever, unless it is the partner's own account (its
    Telegram login is the partner's); that is decided once, at that purchase. Every
    payment of a partner's account is the partner's sale. A payment with net revenue takes the account's next
    number in the campaign and ``fullSharePercent`` of its net revenue up to ``fullSharePayments``,
    ``laterSharePercent`` after; one without net revenue is recorded without a number or a share. A refund of a
    recorded sale records it again with its amounts and share negative. Sandbox events and the voucher store (its
    price is nominal) are nothing. One entry of each kind per store transaction: a retried webhook records nothing
    more.
    """

    async def __execute__(
            self: Self,
            request: RecordPartnerSaleRequest,
    ) -> BaseUseCaseResponse[RecordPartnerSaleResponse]:
        if not request.production or request.store == Store.VOUCHER.value:
            return BaseUseCaseResponse(RecordPartnerSaleResponse())
        terms: Partners = InstalledConfig.partners()

        if request.kind == PartnerEventKind.REFUND:
            entry = await self.refund(request)
        else:
            entry = await self.sale(request, terms)
        if entry is None:
            return BaseUseCaseResponse(RecordPartnerSaleResponse())

        stored = await self.insert_once(entry)
        if stored is None:
            raise ApplicationError(status=409, message=f"payment {entry.payment_number} of the account in "
                                                       f"{entry.campaign_id} was numbered by a concurrent payment")
        self.logger.info(f"Partner {stored.kind.value} {stored.uuid} of {stored.campaign_id}: payment "
                         f"{stored.payment_number}, {stored.share_usd} USD share, transaction {stored.transaction_id}")
        return BaseUseCaseResponse(RecordPartnerSaleResponse(campaign_id=stored.campaign_id, entry_id=stored.uuid))

    @classmethod
    async def account(cls, request: RecordPartnerSaleRequest, terms: Partners) -> PartnerAccount:
        """
        The account's attribution; decided now when this is the first payment seen. A partner's code entry counts
        only when this is the account's first paid purchase ever; a renewal never is one.
        """
        decided = await cls.find_account(request.user_id)
        if decided is not None:
            return decided
        entry = None
        if request.kind == PartnerEventKind.PURCHASE:
            entries = [entry for entry in await cls.promo_entries_of(request.user_id)
                       if terms.is_partner(entry.campaign_id)]
            entry = attributed_entry(entries, request.occurred_at, timedelta(days=terms.attribution_window_days))
        if entry is not None and await cls.is_partners_own_account(request.user_id, entry.campaign_id):
            # The partner's own account (its Telegram login is his) is never his customer.
            logger.info(f"Account {request.user_id} is the partner's own: not of {entry.campaign_id}")
            entry = None
        if entry is not None and not await cls.first_paid_purchase(request):
            entry = None
        decided = await cls.decide_once(PartnerAccount(
            user_id=request.user_id,
            campaign_id=entry.campaign_id if entry else None,
            referral_record_id=entry.uuid if entry else None,
            first_paid_at=request.occurred_at,
            first_transaction_id=request.transaction_id,
        ))
        if decided.campaign_id is not None and decided.first_transaction_id == request.transaction_id:
            # This purchase is the follower's first attributed one: the follower discount is used.
            await request_follower_attribute_sync(request.user_id)
        return decided

    @classmethod
    async def first_paid_purchase(cls, request: RecordPartnerSaleRequest) -> bool:
        """
        The purchase is the account's first paid purchase ever: its Adapty profile, read now that Adapty has
        recorded it, has no more revenue than its price and what nobody paid (``unpaid_revenue_usd``).
        """
        cls.require_revenue(request)
        profile = await adapty_client().profile(request.user_id)
        if profile is None:
            raise ApplicationError(status=502, message=f"Adapty has no profile of the payer of {request.event_id}")
        unpaid_revenue = await cls.unpaid_revenue_usd(request.user_id)
        return is_first_paid_purchase(usd(profile.total_revenue_usd), request.revenue.price_usd, unpaid_revenue)

    @classmethod
    def require_revenue(cls, request: RecordPartnerSaleRequest) -> None:
        if request.revenue is None:
            raise ApplicationError(status=422, message=f"{request.event_type} {request.event_id} of a partner's "
                                                       f"account carries no revenue")

    @classmethod
    async def sale(cls, request: RecordPartnerSaleRequest, terms: Partners) -> PartnerSale | None:
        """The sale of a payment of a partner's account, with its number and share; None for anyone else's."""
        account = await cls.account(request, terms)
        if account.campaign_id is None:
            return None
        recorded = await cls.find_sale(request.transaction_id, PartnerSaleKind.SALE)
        if recorded is not None:
            return recorded
        cls.require_revenue(request)
        payment_number, share_percent = None, 0.0
        if request.revenue.net_revenue_usd != 0:
            payment_number = await cls.count_sales_of(request.user_id, account.campaign_id) + 1
            share_percent = terms.share_percent(payment_number)
        share_usd = (request.revenue.net_revenue_usd * Decimal(str(share_percent)) / 100).quantize(CENT, ROUND_HALF_UP)
        return PartnerSale(
            campaign_id=account.campaign_id,
            user_id=request.user_id,
            kind=PartnerSaleKind.SALE,
            event_id=request.event_id,
            event_type=request.event_type,
            store=request.store,
            vendor_product_id=request.vendor_product_id,
            transaction_id=request.transaction_id,
            original_transaction_id=request.original_transaction_id,
            revenue=request.revenue,
            payment_number=payment_number,
            share_percent=share_percent,
            share_usd=share_usd,
            occurred_at=request.occurred_at,
            occurred_ts=int(request.occurred_at.timestamp()),
            referral_record_id=account.referral_record_id,
        )

    @classmethod
    async def refund(cls, request: RecordPartnerSaleRequest) -> PartnerSale | None:
        """The recorded sale of the transaction with its amounts and share negative; None when none is recorded."""
        sale = await cls.find_sale(request.transaction_id, PartnerSaleKind.SALE)
        if sale is None:
            return None
        return PartnerSale(
            **sale.model_dump(include={"campaign_id", "user_id", "store", "vendor_product_id", "transaction_id",
                                       "original_transaction_id", "payment_number", "share_percent",
                                       "referral_record_id"}),
            kind=PartnerSaleKind.REFUND,
            event_id=request.event_id,
            event_type=request.event_type,
            revenue=sale.revenue.negated(),
            share_usd=-sale.share_usd,
            occurred_at=request.occurred_at,
            occurred_ts=int(request.occurred_at.timestamp()),
        )
