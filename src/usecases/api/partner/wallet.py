"""Use case: a partner sets the address for USDC on Polygon (PoS) payouts go to."""
from datetime import UTC, datetime
from typing import Self

from adapters.telegram.alert import alert
from model.partner import is_evm_address
from sdk.repository.mongo.query_builder import QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.storage.shortcuts import get_partner_storage

from .base import BasePartnerUseCase
from .exceptions import InvalidWallet
from .models import SetPartnerWalletRequest, SetPartnerWalletResponse

WALLET_ALERT = "PARTNER_WALLET_CHANGE"


class SetPartnerWalletUseCase(BasePartnerUseCase):
    """
    The sender's partner campaign pays out to ``wallet`` from now on; a request already open keeps the wallet it
    was made with. Refused for an account that is no partner's and for a text that is no address for USDC on
    Polygon (PoS) (model/partner/wallet.py). A new wallet is alerted to the operators.
    """

    async def __execute__(
            self: Self,
            request: SetPartnerWalletRequest,
    ) -> BaseUseCaseResponse[SetPartnerWalletResponse]:
        partner = await self.partner_of(request.user_id)
        wallet = request.wallet.strip()
        if not is_evm_address(wallet):
            raise InvalidWallet()
        if wallet == partner.wallet:
            return BaseUseCaseResponse(SetPartnerWalletResponse(campaign_id=partner.campaign_id, wallet=wallet,
                                                                changed=False))
        changed = partner.model_copy(update={"wallet": wallet, "wallet_set_at": datetime.now(UTC)})
        await get_partner_storage().update(item=changed, spec=QueryBuilder({"campaign_id": partner.campaign_id}),
                                           upsert=False)
        await alert(self.logger, WALLET_ALERT, "a partner set a payout wallet; later payout requests go to it",
                    campaign=partner.campaign_id, wallet=wallet, previous=partner.wallet or "none")
        return BaseUseCaseResponse(SetPartnerWalletResponse(campaign_id=partner.campaign_id, wallet=wallet,
                                                            changed=True))
