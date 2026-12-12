"""Admin use case: make a batch of voucher keys of one product for a reseller."""
from typing import Self

from model.voucher import VoucherBatch, VoucherKey, displayed_voucher_key, new_voucher_key
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.voucher.base import BaseVoucherUseCase
from usecases.api.voucher.exceptions import VoucherKeyGenerationFailed
from usecases.api.voucher.models import CreateVoucherBatchRequest, CreateVoucherBatchResponse
from usecases.api.voucher.products import voucher_product

# Rounds of drawing new keys for the ones that already exist (80 random bits: a clash is not expected).
MAX_DRAWS = 5


class CreateVoucherBatchUseCase(BaseVoucherUseCase):
    """
    Make ``count`` ACTIVE keys of a catalogue subscription for a reseller. The keys are in the
    response only: they are not shown again (the stats tell how many are left, not which).
    """

    async def __execute__(
            self: Self,
            request: CreateVoucherBatchRequest,
    ) -> BaseUseCaseResponse[CreateVoucherBatchResponse]:
        voucher_product(request.product_id)
        keys: list[str] = await self.new_keys(request.count)
        batch = VoucherBatch(reseller=request.reseller, product_id=request.product_id, count=request.count,
                             wholesale_price=request.wholesale_price, wholesale_currency=request.wholesale_currency,
                             note=request.note)
        await self.create_batch(batch)
        for key in keys:
            await self.create_key(VoucherKey(key=key, product_id=batch.product_id, batch_id=batch.batch_id,
                                             reseller=batch.reseller, wholesale_price=batch.wholesale_price,
                                             wholesale_currency=batch.wholesale_currency,
                                             created_at=batch.created_at))
        self.logger.info("voucher batch %s: %s keys of %s for %s at %s %s", batch.batch_id, batch.count,
                         batch.product_id, batch.reseller, batch.wholesale_price, batch.wholesale_currency)
        return BaseUseCaseResponse(CreateVoucherBatchResponse(
            batch_id=batch.batch_id,
            product_id=batch.product_id,
            reseller=batch.reseller,
            count=batch.count,
            wholesale_price=batch.wholesale_price,
            wholesale_currency=batch.wholesale_currency,
            keys=[displayed_voucher_key(key) for key in keys],
        ))

    @classmethod
    async def new_keys(cls, count: int) -> list[str]:
        """``count`` distinct keys no voucher has yet.

        Raises:
            VoucherKeyGenerationFailed: still clashing after MAX_DRAWS rounds
        """
        keys: set[str] = set()
        for _ in range(MAX_DRAWS):
            while len(keys) < count:
                keys.add(new_voucher_key())
            keys -= await cls.existing_keys(sorted(keys))
            if len(keys) == count:
                return sorted(keys)
        raise VoucherKeyGenerationFailed()
