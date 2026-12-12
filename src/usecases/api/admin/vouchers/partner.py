"""
Admin use cases: give a voucher batch to a partner, whose cabinet then lists its keys (giveaway keys), or take it back.
Giving is an operator's explicit act; the keys stay as they are (active, redeemed or revoked).
"""
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig

from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.exceptions import NotAPartnerCampaign, PartnerCampaignNotFound
from usecases.api.voucher.base import BaseVoucherUseCase
from usecases.api.voucher.exceptions import VoucherBatchNotFound, VoucherBatchOfAnotherPartner
from usecases.api.voucher.models import (GiveVoucherBatchToPartnerRequest, TakeVoucherBatchFromPartnerRequest,
                                         VoucherBatchSummary)

from .list_batches import ListVoucherBatchesUseCase


class GiveVoucherBatchToPartnerUseCase(BaseVoucherUseCase, BasePartnerUseCase):
    """
    The batch is given to the partner campaign. Refused: a campaign of no partner, an unknown batch, a batch given to
    another partner (take it back first). Giving it to the same partner again changes nothing.
    """

    async def __execute__(
            self: Self,
            request: GiveVoucherBatchToPartnerRequest,
    ) -> BaseUseCaseResponse[VoucherBatchSummary]:
        if not request.campaign_id.startswith(InstalledConfig.partners().campaign_prefix):
            raise NotAPartnerCampaign()
        if await self.find_partner(request.campaign_id) is None:
            raise PartnerCampaignNotFound()
        if await self.find_batch(request.batch_id) is None:
            raise VoucherBatchNotFound()
        batch = await self.give_batch_to_partner(request.batch_id, request.campaign_id, datetime.now(UTC))
        if batch is None:
            raise VoucherBatchOfAnotherPartner()
        self.logger.info("voucher batch %s given to %s", batch.batch_id, batch.partner_campaign_id)
        return BaseUseCaseResponse(await ListVoucherBatchesUseCase.summary(batch))


class TakeVoucherBatchFromPartnerUseCase(BaseVoucherUseCase):
    """The batch is given to no partner: its keys leave the partner's cabinet. Keys he shared stay valid."""

    async def __execute__(
            self: Self,
            request: TakeVoucherBatchFromPartnerRequest,
    ) -> BaseUseCaseResponse[VoucherBatchSummary]:
        batch = await self.take_batch_from_partner(request.batch_id)
        if batch is None:
            raise VoucherBatchNotFound()
        self.logger.info("voucher batch %s taken from its partner", batch.batch_id)
        return BaseUseCaseResponse(await ListVoucherBatchesUseCase.summary(batch))
