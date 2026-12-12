"""Admin use case: the voucher batches with how many of their keys are active, redeemed, revoked."""
from typing import Self

from model.voucher import VoucherBatch, VoucherStatus
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.voucher.base import BaseVoucherUseCase
from usecases.api.voucher.models import ListVoucherBatchesRequest, ListVoucherBatchesResponse, VoucherBatchSummary


class ListVoucherBatchesUseCase(BaseVoucherUseCase):
    """Every batch, the newest first, with its counts by status."""

    async def __execute__(
            self: Self,
            request: ListVoucherBatchesRequest,
    ) -> BaseUseCaseResponse[ListVoucherBatchesResponse]:
        batches = [await self.summary(batch) for batch in await self.list_batches()]
        return BaseUseCaseResponse(ListVoucherBatchesResponse(batches=batches))

    @classmethod
    async def summary(cls, batch: VoucherBatch) -> VoucherBatchSummary:
        return VoucherBatchSummary(
            batch_id=batch.batch_id,
            reseller=batch.reseller,
            product_id=batch.product_id,
            count=batch.count,
            wholesale_price=batch.wholesale_price,
            wholesale_currency=batch.wholesale_currency,
            active=await cls.count_keys(batch.batch_id, VoucherStatus.ACTIVE),
            redeemed=await cls.count_keys(batch.batch_id, VoucherStatus.REDEEMED),
            revoked=await cls.count_keys(batch.batch_id, VoucherStatus.REVOKED),
            created_at=batch.created_at,
            note=batch.note,
            partner_campaign_id=batch.partner_campaign_id,
            partner_assigned_at=batch.partner_assigned_at,
        )
