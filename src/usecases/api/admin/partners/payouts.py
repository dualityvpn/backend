"""Operator use cases of partner payout requests: the open ones, and marking one paid or rejected."""
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from duality_config.catalog import InstalledConfig

from adapters.notifications.telegram_messages import TelegramNotice
from model.partner import (PartnerPayout, PayoutStatus, is_evm_address, is_evm_transaction_hash, payout_flags,
                           wallet_flags)
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.exceptions import InvalidTransactionHash, InvalidWallet, PayoutNotFound, PayoutNotOpen
from usecases.api.partner.models import (DecidedPayoutResponse, MarkPayoutPaidRequest, OpenPayout, OpenPayoutsRequest,
                                         OpenPayoutsResponse, RejectPayoutRequest)
from usecases.api.partner.notices import amount_text, tell_partner
from usecases.storage.shortcuts import get_partner_payout_storage


class OpenPartnerPayoutsUseCase(BasePartnerUseCase):
    """
    The open payout requests, oldest first, each with the day it is due, whether that has passed and what of the
    campaign's sales and of its wallet to check before paying (model/partner/review.py).
    """

    async def __execute__(
            self: Self,
            request: OpenPayoutsRequest,
    ) -> BaseUseCaseResponse[OpenPayoutsResponse]:
        within_days = InstalledConfig.partners().payout_within_days
        now = datetime.now(UTC)
        payouts = [OpenPayout(payout=payout, due_by=payout.due_by(within_days),
                              overdue=payout.is_overdue(now, within_days),
                              flags=payout_flags(await self.sales_of_campaign(payout.campaign_id))
                              + wallet_flags(payout.wallet))
                   for payout in await self.open_payouts()]
        return BaseUseCaseResponse(OpenPayoutsResponse(payout_within_days=within_days, payouts=payouts))


class BaseDecidePayoutUseCase(BasePartnerUseCase):
    """Base class of the operator's decisions on an open payout request."""

    @classmethod
    async def decide(cls, payout_id: UUID, changes: dict) -> PartnerPayout:
        """
        Write ``changes`` to the request while it is open, in one write. PayoutNotFound for an unknown request,
        PayoutNotOpen for one paid or rejected already.
        """
        storage = get_partner_payout_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(payout_id)}))
        spec.add(QueryBuilder({"status": PayoutStatus.REQUESTED.value}))
        decided = await storage.update_matching(spec=spec, custom_update_set={"$set": changes})
        if decided is not None:
            return decided
        if await storage.get_single(spec=QueryBuilder({"uuid": str(payout_id)})) is None:
            raise PayoutNotFound()
        raise PayoutNotOpen()

    @classmethod
    async def tell(cls, payout: PartnerPayout, notice: TelegramNotice, **params: str) -> bool:
        """Tell the campaign's partner in the customer bot; False when the campaign has none or it failed."""
        partner = await cls.find_partner(payout.campaign_id)
        if partner is None:
            return False
        return await tell_partner(partner, notice, amount=amount_text(payout.amount_usd), **params)


class MarkPartnerPayoutPaidUseCase(BaseDecidePayoutUseCase):
    """
    An open request was paid by the Polygon transaction ``tx_hash``: recorded, and the partner is told. Refused
    (InvalidWallet) for a request made to an address that is no USDC (Polygon PoS) one, which is never paid.
    """

    async def __execute__(
            self: Self,
            request: MarkPayoutPaidRequest,
    ) -> BaseUseCaseResponse[DecidedPayoutResponse]:
        tx_hash = request.tx_hash.strip()
        if not is_evm_transaction_hash(tx_hash):
            raise InvalidTransactionHash()
        open_payout = await get_partner_payout_storage().get_single(
            spec=QueryBuilder({"uuid": str(request.payout_id)}))
        if open_payout is not None and not is_evm_address(open_payout.wallet):
            raise InvalidWallet()
        payout = await self.decide(request.payout_id, {
            "status": PayoutStatus.PAID.value, "tx_hash": tx_hash, "decided_by": request.operator,
            "decided_at": datetime.now(UTC),
        })
        self.logger.info(f"Partner payout {payout.uuid} of {payout.campaign_id} paid: {payout.amount_usd} USD")
        notified = await self.tell(payout, TelegramNotice.PARTNER_PAYOUT_PAID, wallet=payout.wallet, tx=tx_hash)
        return BaseUseCaseResponse(DecidedPayoutResponse(payout=payout, partner_notified=notified))


class RejectPartnerPayoutUseCase(BaseDecidePayoutUseCase):
    """An open request is rejected with a reason: its amount is back in the balance, and the partner is told."""

    async def __execute__(
            self: Self,
            request: RejectPayoutRequest,
    ) -> BaseUseCaseResponse[DecidedPayoutResponse]:
        reason = request.reason.strip()
        payout = await self.decide(request.payout_id, {
            "status": PayoutStatus.REJECTED.value, "reason": reason, "decided_by": request.operator,
            "decided_at": datetime.now(UTC),
        })
        self.logger.info(f"Partner payout {payout.uuid} of {payout.campaign_id} rejected")
        notified = await self.tell(payout, TelegramNotice.PARTNER_PAYOUT_REJECTED, reason=reason)
        return BaseUseCaseResponse(DecidedPayoutResponse(payout=payout, partner_notified=notified))
