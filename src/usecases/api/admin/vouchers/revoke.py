"""Admin use cases: take back the keys of a batch, or one key, that are not redeemed yet."""
from typing import Self

from model.voucher import VoucherKey, VoucherStatus, normalized_voucher_key
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.voucher.base import BaseVoucherUseCase
from usecases.api.voucher.exceptions import VoucherBatchNotFound, VoucherKeyAlreadyRedeemed, VoucherKeyNotFound
from usecases.api.voucher.models import (
    RevokeVoucherBatchRequest,
    RevokeVoucherKeyRequest,
    RevokeVoucherKeyResponse,
    VoucherBatchSummary,
)

from .list_batches import ListVoucherBatchesUseCase


class RevokeVoucherBatchUseCase(BaseVoucherUseCase):
    """Every ACTIVE key of the batch becomes REVOKED; redeemed keys and the subscriptions they gave stay."""

    async def __execute__(
            self: Self,
            request: RevokeVoucherBatchRequest,
    ) -> BaseUseCaseResponse[VoucherBatchSummary]:
        batch = await self.find_batch(request.batch_id)
        if batch is None:
            raise VoucherBatchNotFound()
        await self.revoke_active_keys_of(batch.batch_id)
        self.logger.info("voucher batch %s revoked", batch.batch_id)
        return BaseUseCaseResponse(await ListVoucherBatchesUseCase.summary(batch))


class RevokeVoucherKeyUseCase(BaseVoucherUseCase):
    """One ACTIVE key becomes REVOKED. A redeemed key is refused: its subscription is not taken back here."""

    async def __execute__(
            self: Self,
            request: RevokeVoucherKeyRequest,
    ) -> BaseUseCaseResponse[RevokeVoucherKeyResponse]:
        key: str | None = normalized_voucher_key(request.key)
        if key is None:
            raise VoucherKeyNotFound()
        revoked: VoucherKey | None = await self.revoke_active_key(key)
        if revoked is None:
            existing: VoucherKey | None = await self.find_key(key)
            if existing is None:
                raise VoucherKeyNotFound()
            if existing.status == VoucherStatus.REDEEMED:
                raise VoucherKeyAlreadyRedeemed()
            revoked = existing  # revoked before
        self.logger.info("voucher %s of batch %s revoked", revoked.uuid, revoked.batch_id)
        return BaseUseCaseResponse(RevokeVoucherKeyResponse(batch_id=revoked.batch_id, status=revoked.status))
