"""Voucher keys: one-time activation keys a reseller buys in batches and sells; a key redeemed gives a subscription."""
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from sdk.domain import BaseDomain

# Upper-case letters and digits without the ones read alike (0/O, 1/I): 32 symbols, 5 bits each.
KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
KEY_LENGTH = 16  # 80 random bits
KEY_GROUP = 4  # shown as XXXX-XXXX-XXXX-XXXX

# What the reseller pays for one key: Adapty gets it as the price of the key's redemption.
WholesalePrice = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2,
                                          description="What the reseller pays for one key")]
# ISO 4217 code of a wholesale price.
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$", description="ISO 4217 currency code")]
WHOLESALE_CURRENCY = "USD"


def new_voucher_key() -> str:
    """A new key, as it is stored: KEY_LENGTH symbols of KEY_ALPHABET from a cryptographic source."""
    return "".join(secrets.choice(KEY_ALPHABET) for _ in range(KEY_LENGTH))


def normalized_voucher_key(typed: str) -> str | None:
    """
    The stored form of a key as a person typed it: upper case, without dashes and spaces.
    None when it cannot be a key (wrong length or a symbol outside the alphabet).
    """
    key = "".join(typed.split()).replace("-", "").upper()
    if len(key) != KEY_LENGTH or any(symbol not in KEY_ALPHABET for symbol in key):
        return None
    return key


def displayed_voucher_key(key: str) -> str:
    """A stored key as it is printed for a buyer: XXXX-XXXX-XXXX-XXXX."""
    return "-".join(key[start:start + KEY_GROUP] for start in range(0, len(key), KEY_GROUP))


class VoucherStatus(Enum):
    ACTIVE = "active"
    REDEEMED = "redeemed"
    REVOKED = "revoked"


class VoucherBatch(BaseDomain):
    """Keys made at once for one reseller, of one product."""

    @classmethod
    def identity(cls) -> str:
        return "voucher_batches"

    batch_id: UUID = Field(default_factory=uuid4)
    reseller: str = Field(description="Free-text label of the reseller (no personal data)")
    product_id: str = Field(description="Config product id of the subscription the keys give")
    count: int = Field(description="How many keys the batch was made with")
    wholesale_price: WholesalePrice
    wholesale_currency: CurrencyCode
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    note: str | None = Field(default=None)
    partner_campaign_id: str | None = Field(default=None, description="The partner campaign the batch is given to: "
                                                                      "its keys show in that partner's cabinet")
    partner_assigned_at: datetime | None = Field(default=None)


class VoucherKey(BaseDomain):
    """One key: ACTIVE until it is redeemed once (REDEEMED) or taken back (REVOKED)."""

    @classmethod
    def identity(cls) -> str:
        return "voucher_keys"

    uuid: UUID = Field(default_factory=uuid4)
    key: str = Field(description="The key as stored: upper case, no dashes")
    product_id: str = Field(description="Config product id of the subscription the key gives")
    batch_id: UUID
    reseller: str
    wholesale_price: WholesalePrice = Field(description="The batch's price of one key")
    wholesale_currency: CurrencyCode
    status: VoucherStatus = Field(default=VoucherStatus.ACTIVE)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    redeemed_at: datetime | None = Field(default=None)
    redeemed_by: UUID | None = Field(default=None, description="The account that redeemed the key")
    access_until: datetime | None = Field(default=None, description="End of the subscription the redemption gave")


class VoucherBatchPartner(BaseModel):
    """The fields of a batch an operator's assignment to a partner writes (and its removal clears)."""

    partner_campaign_id: str | None = None
    partner_assigned_at: datetime | None = None

    def stored(self) -> dict:
        """The fields as a batch's document holds them (the form VoucherBatch.serialize writes)."""
        return self.model_dump(mode="json")


class VoucherRedemption(BaseModel):
    """The fields of a key a redemption writes (and its rollback clears), as one partial update."""

    status: VoucherStatus
    redeemed_at: datetime | None = None
    redeemed_by: UUID | None = None
    access_until: datetime | None = None

    def stored(self) -> dict:
        """The fields as a key's document holds them (the form VoucherKey.serialize writes)."""
        return self.model_dump(mode="json")
