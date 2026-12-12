"""An account redeems a voucher key and gets the subscription of its product."""
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from duality_config.catalog import CatalogEntry
from model.account import UserAccount
from model.voucher import VoucherKey, VoucherStatus, normalized_voucher_key
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.profile.base import BaseProfileUseCase

from .base import BaseVoucherUseCase
from .exceptions import VoucherAccountSubscribed, VoucherKeyAlreadyRedeemed, VoucherKeyNotFound, VoucherProductGone
from .grant import VoucherGrant, voucher_grant
from .models import RedeemVoucherRequest, RedeemVoucherResponse
from .products import voucher_product_or_none


class RedeemVoucherUseCase(BaseVoucherUseCase):
    """
    Redeem a key once: ACTIVE -> REDEEMED in one conditional write (two redemptions of a key at once:
    one wins), then the subscription is given. If it cannot be given the key goes back to ACTIVE.
    An account that holds a subscription is refused before the key is touched.
    """

    def __init__(self, grant: VoucherGrant | None = None):
        """
        Args:
            grant: how the subscription is given; ``voucher_grant()`` by default
        """
        self.grant: VoucherGrant = grant or voucher_grant()

    async def __execute__(self: Self, request: RedeemVoucherRequest) -> BaseUseCaseResponse[RedeemVoucherResponse]:
        key: str | None = normalized_voucher_key(request.key)
        if key is None:
            raise VoucherKeyNotFound()
        await self.check_account(request.user_id)
        voucher: VoucherKey | None = await self.take_active_key(key, request.user_id, datetime.now(UTC))
        if voucher is None:
            raise await self.refusal(key)

        product: CatalogEntry | None = voucher_product_or_none(voucher.product_id)
        if product is None:
            await self.release_key(voucher)
            raise VoucherProductGone()
        try:
            access_until: datetime = await self.grant.grant(voucher, product)
        except Exception as error:
            await self.release_key(voucher)
            self.logger.warning("voucher %s not granted to %s (%s): back to active",
                                voucher.uuid, voucher.redeemed_by, type(error).__name__)
            raise
        await self.record_access_until(voucher, access_until)
        self.logger.info("voucher %s of batch %s redeemed by %s", voucher.uuid, voucher.batch_id, voucher.redeemed_by)
        return BaseUseCaseResponse(RedeemVoucherResponse(
            product_id=voucher.product_id,
            access_level=product.access_level,
            period_months=product.period_months,
            access_until=access_until,
        ))

    @classmethod
    async def check_account(cls, user_id: UUID) -> None:
        """
        The account may redeem: it holds no subscription that runs, from any store, and no lifetime access
        (a voucher period would pay again for days it has).

        Raises:
            ApplicationError: no active account (404)
            VoucherAccountSubscribed: it holds one
        """
        user: UserAccount | None = await BaseProfileUseCase.find_user(user_id)
        if user is None:
            raise ApplicationError(status=404, message="User not found")
        if user.tier.is_life_time or user.tier.has_active_subscription:
            raise VoucherAccountSubscribed()

    @classmethod
    async def refusal(cls, key: str) -> ApplicationError:
        """Why a key that could not be taken is refused: redeemed before; otherwise not found (unknown or revoked)."""
        voucher: VoucherKey | None = await cls.find_key(key)
        if voucher is not None and voucher.status == VoucherStatus.REDEEMED:
            return VoucherKeyAlreadyRedeemed()
        return VoucherKeyNotFound()
