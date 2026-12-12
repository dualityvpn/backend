"""
The kinds of code one field accepts, behind one interface: each says whether a typed code is of its
kind and redeems it with its own use case and its own storage (``voucher_keys``, ``referral_codes``).
"""
from typing import Protocol
from uuid import UUID

from model.voucher import normalized_voucher_key
from usecases.api.referral.models import ApplyReferralCodeRequest
from usecases.api.referral.usecases import ApplyReferralCodeUseCase
from usecases.api.voucher.models import RedeemVoucherRequest
from usecases.api.voucher.redeem import RedeemVoucherUseCase

from .models import RedeemedCode, ReferralApplied, VoucherRedeemed


class RedeemableCode(Protocol):
    """A kind of code a person can type."""

    def claims(self, typed: str) -> bool:
        """Whether ``typed`` has the form of this kind (no lookup)."""
        ...

    async def redeem(self, user_id: UUID, typed: str) -> RedeemedCode:
        """
        Redeem ``typed`` for ``user_id``.

        Raises:
            ApplicationError: the use case of the kind refused it
        """
        ...


class VoucherCodes:
    """A reseller's voucher key: 16 symbols of the key alphabet, dashes, spaces and case aside."""

    def __init__(self, use_case: RedeemVoucherUseCase | None = None):
        self.use_case: RedeemVoucherUseCase = use_case or RedeemVoucherUseCase()

    def claims(self, typed: str) -> bool:
        return normalized_voucher_key(typed) is not None

    async def redeem(self, user_id: UUID, typed: str) -> RedeemedCode:
        response = await self.use_case.execute(RedeemVoucherRequest(user_id=user_id, key=typed))
        response.raise_for_first_error()
        return VoucherRedeemed(**response.value.model_dump())


class ReferralCodes:
    """A person's referral code or an operator's promo code: every code no other kind claims."""

    def __init__(self, use_case: ApplyReferralCodeUseCase | None = None):
        self.use_case: ApplyReferralCodeUseCase = use_case or ApplyReferralCodeUseCase()

    def claims(self, typed: str) -> bool:
        return True

    async def redeem(self, user_id: UUID, typed: str) -> RedeemedCode:
        response = await self.use_case.execute(ApplyReferralCodeRequest(user_id=user_id, referral_code=typed.strip()))
        response.raise_for_first_error()
        return ReferralApplied(**response.value.model_dump())


def code_kinds() -> tuple[RedeemableCode, ...]:
    """The kinds with a form of their own, asked in this order."""
    return (VoucherCodes(),)


def fallback_code_kind() -> RedeemableCode:
    """The kind of a code no other kind claims."""
    return ReferralCodes()
