"""Use case: a partner requests the payout of the available balance."""
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig
from pymongo.errors import DuplicateKeyError

from adapters.telegram.alert import alert
from model.partner import PartnerPayout, PayoutState
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.storage.shortcuts import get_partner_payout_storage

from .exceptions import PayoutNotAvailable
from .models import PartnerAccountRequest, RequestPartnerPayoutResponse
from .notices import amount_text
from .payouts import BasePartnerPayoutUseCase

PAYOUT_ALERT = "PARTNER_PAYOUT_REQUESTED"


class RequestPartnerPayoutUseCase(BasePartnerPayoutUseCase):
    """
    Records a payout request of the sender's whole available balance (payable, less paid and requested) to the
    partner's wallet, and alerts the operators. Refused while a request is open, without a USDC (Polygon PoS)
    wallet (a TRC-20 address set before is none), and while the balance is below ``minimumPayoutUsd``. Of two
    requests at once, the unique index of open requests keeps one.
    """

    async def __execute__(
            self: Self,
            request: PartnerAccountRequest,
    ) -> BaseUseCaseResponse[RequestPartnerPayoutResponse]:
        partner = await self.partner_of(request.user_id)
        terms = InstalledConfig.partners()
        now = datetime.now(UTC)
        overview = await self.overview_of(partner, terms, now)
        if overview.payout_state != PayoutState.AVAILABLE:
            raise PayoutNotAvailable(message=f"Payout not available: {overview.payout_state.value}")

        payout = PartnerPayout(campaign_id=partner.campaign_id, amount_usd=overview.available_usd,
                               wallet=partner.payout_wallet, requested_at=now, requested_ts=int(now.timestamp()))
        try:
            await get_partner_payout_storage().create(payout)
        except DuplicateKeyError:
            raise PayoutNotAvailable(message=f"Payout not available: {PayoutState.REQUESTED.value}")
        await alert(self.logger, PAYOUT_ALERT, "a partner requested a payout",
                    request=payout.uuid, campaign=payout.campaign_id, amount=amount_text(payout.amount_usd),
                    wallet=payout.wallet, pay_by=f"{payout.due_by(terms.payout_within_days):%Y-%m-%d}")
        return BaseUseCaseResponse(RequestPartnerPayoutResponse(payout=payout,
                                                                payout_within_days=terms.payout_within_days))
