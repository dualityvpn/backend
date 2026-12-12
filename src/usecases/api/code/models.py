"""Requests and responses of redeeming a typed code."""
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from sdk.usecase import BaseUseCaseRequest, BaseUseCaseResponseData
from usecases.api.referral.models import ApplyReferralCodeResponse
from usecases.api.voucher.models import RedeemVoucherResponse

TYPED_CODE_MAX_LENGTH = 64


class CodeKind(str, Enum):
    """What a typed code turned out to be."""
    VOUCHER = "voucher"
    REFERRAL = "referral"  # a person's referral code or an operator's promo code


class RedeemCodeRequest(BaseUseCaseRequest):
    user_id: UUID
    code: str = Field(max_length=TYPED_CODE_MAX_LENGTH, description="The code as typed")


class VoucherRedeemed(RedeemVoucherResponse):
    kind: Literal[CodeKind.VOUCHER] = CodeKind.VOUCHER


class ReferralApplied(ApplyReferralCodeResponse):
    kind: Literal[CodeKind.REFERRAL] = CodeKind.REFERRAL


RedeemedCode = Annotated[VoucherRedeemed | ReferralApplied, Field(discriminator="kind")]


class RedeemCodeResponse(BaseUseCaseResponseData):
    redeemed: RedeemedCode
