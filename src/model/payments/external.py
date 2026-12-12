"""A payment with a payment method of the catalogue outside the stores and Stripe, as its provider reports it."""
from datetime import UTC, datetime
from enum import Enum
from uuid import UUID, uuid4

from pydantic import Field

from sdk.domain import BaseDomain


class ExternalPaymentStatus(Enum):
    # The checkout was made; the provider has reported nothing yet.
    PENDING = "PENDING"
    # Credited, and the period it pays is registered in Adapty.
    PAID = "PAID"
    # Not paid (declined, expired); the provider may still report it paid.
    FAILED = "FAILED"
    # Part of the money went back; the rest stays credited and the access stays.
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    # Under the provider's review, the money held; the access stays until it is refunded.
    DISPUTED = "DISPUTED"
    # All the money went back and the refund is registered in Adapty. Final.
    REFUNDED = "REFUNDED"


class ExternalPayment(BaseDomain):
    """One checkout of a product with a payment method, and what its provider reported about it since."""

    @classmethod
    def identity(cls) -> str:
        return "external_payments"

    # Our reference of the payment: the provider gets it with the checkout and reports it back.
    uuid: UUID = Field(default_factory=uuid4)
    method_id: str = Field(description="Id of the method in the catalogue")
    external_id: str = Field(description="The provider's id of the payment; unique per method")
    user_id: UUID
    product_id: str = Field(description="duality-config product id")
    amount: float = Field(description="Price of the product with the method, as charged")
    currency: str
    status: ExternalPaymentStatus = ExternalPaymentStatus.PENDING
    refunded_amount: float = Field(default=0.0, description="Returned so far, as the provider totals it")

    # When the period was registered in Adapty (once), the id Adapty knows it by (the provider's id, hashed when
    # too long), the moment the period starts, and its end.
    granted_at: datetime | None = None
    adapty_transaction_id: str | None = None
    paid_at: datetime | None = None
    access_until: datetime | None = None

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_granted(self) -> bool:
        return self.granted_at is not None
