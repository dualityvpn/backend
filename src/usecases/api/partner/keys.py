"""
Use case: the voucher keys an operator gave the partner (docs/PARTNERS.md, "Keys from the operator"), for the partner
to give away. Only the batches given to the partner's own campaign; nothing of the accounts that redeemed them.
"""
from datetime import datetime
from typing import Self

from model.voucher import VoucherBatch, VoucherKey, VoucherStatus, displayed_voucher_key
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.voucher.base import BaseVoucherUseCase
from usecases.api.voucher.products import voucher_product_or_none

from .base import BasePartnerUseCase
from .models import PartnerAccountRequest, PartnerKeysResponse, PartnerKeyView

# The order the cabinet lists keys in: what can still be given away first.
STATUS_ORDER = {VoucherStatus.ACTIVE: 0, VoucherStatus.REDEEMED: 1, VoucherStatus.REVOKED: 2}


class ListPartnerKeysUseCase(BasePartnerUseCase, BaseVoucherUseCase):
    """The keys of every voucher batch given to the partner's campaign. PartnerNotBound for an account of no partner."""

    async def __execute__(
            self: Self,
            request: PartnerAccountRequest,
    ) -> BaseUseCaseResponse[PartnerKeysResponse]:
        partner = await self.partner_of(request.user_id)
        batches = {batch.batch_id: batch for batch in await self.batches_of_partner(partner.campaign_id)}
        keys = await self.keys_of_batches(list(batches))
        views = [self.view_of(key, batches[key.batch_id]) for key in keys]
        views.sort(key=self.listing_order)
        return BaseUseCaseResponse(PartnerKeysResponse(keys=views))

    @classmethod
    def view_of(cls, key: VoucherKey, batch: VoucherBatch) -> PartnerKeyView:
        product = voucher_product_or_none(key.product_id)
        return PartnerKeyView(key=displayed_voucher_key(key.key), product_id=key.product_id,
                              access_level=product.access_level if product else None,
                              period_months=product.period_months if product else None,
                              status=key.status, redeemed_at=key.redeemed_at, given_at=batch.partner_assigned_at)

    @staticmethod
    def listing_order(view: PartnerKeyView) -> tuple[int, float, str]:
        """Active, redeemed (latest first), revoked; then by key, so the list does not move between reads."""
        redeemed: datetime | None = view.redeemed_at
        return STATUS_ORDER[view.status], -(redeemed.timestamp() if redeemed else 0), view.key
