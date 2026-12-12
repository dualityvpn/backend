"""Requests and responses of the voucher use cases."""
from datetime import datetime
from uuid import UUID

from pydantic import Field

from model.voucher import WHOLESALE_CURRENCY, CurrencyCode, VoucherStatus, WholesalePrice
from sdk.usecase import BaseUseCaseRequest, BaseUseCaseResponseData

# A reseller label is an id the operator chooses (letters, digits, "_", "-", "."), never a person's name or contact.
RESELLER_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
MAX_BATCH_SIZE = 1000


class RedeemVoucherRequest(BaseUseCaseRequest):
    user_id: UUID
    key: str = Field(max_length=64, description="The key as typed, with or without dashes, any case")


class RedeemVoucherResponse(BaseUseCaseResponseData):
    product_id: str
    access_level: str
    period_months: int
    access_until: datetime


class CreateVoucherBatchRequest(BaseUseCaseRequest):
    product_id: str = Field(description="Config product id of a subscription of the catalogue")
    count: int = Field(ge=1, le=MAX_BATCH_SIZE, description="How many keys to make")
    reseller: str = Field(pattern=RESELLER_PATTERN, description="Reseller label (an id, no personal data)")
    wholesale_price: WholesalePrice = Field(description="What the reseller pays for one key, e.g. 4.50")
    wholesale_currency: CurrencyCode = WHOLESALE_CURRENCY
    note: str | None = Field(default=None, max_length=200)


class CreateVoucherBatchResponse(BaseUseCaseResponseData):
    batch_id: UUID
    product_id: str
    reseller: str
    count: int
    wholesale_price: WholesalePrice
    wholesale_currency: CurrencyCode
    keys: list[str] = Field(description="The keys, XXXX-XXXX-XXXX-XXXX; shown once, not retrievable later")


class ListVoucherBatchesRequest(BaseUseCaseRequest):
    pass


class VoucherBatchSummary(BaseUseCaseResponseData):
    batch_id: UUID
    reseller: str
    product_id: str
    count: int
    wholesale_price: WholesalePrice
    wholesale_currency: CurrencyCode
    active: int
    redeemed: int
    revoked: int
    created_at: datetime
    note: str | None = None
    partner_campaign_id: str | None = Field(default=None, description="The partner campaign the batch is given to")
    partner_assigned_at: datetime | None = None


class ListVoucherBatchesResponse(BaseUseCaseResponseData):
    batches: list[VoucherBatchSummary]


class RevokeVoucherBatchRequest(BaseUseCaseRequest):
    batch_id: UUID


class GiveVoucherBatchToPartnerRequest(BaseUseCaseRequest):
    batch_id: UUID
    campaign_id: str = Field(max_length=64, description="The partner campaign (creator_<name>) the keys are given to")


class TakeVoucherBatchFromPartnerRequest(BaseUseCaseRequest):
    batch_id: UUID


class RevokeVoucherKeyRequest(BaseUseCaseRequest):
    key: str = Field(max_length=64)


class RevokeVoucherKeyResponse(BaseUseCaseResponseData):
    batch_id: UUID
    status: VoucherStatus
