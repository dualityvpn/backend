"""What a provider of a payment method is given and answers: the checkout of an order, and its callbacks."""
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from uuid import UUID

from duality_config.catalog import CatalogEntry, ExternalPrice


@dataclass(frozen=True)
class Buyer:
    """
    The paying account, as far as a provider may need to know it.

    Attributes:
        account_id: Our id of the account
        email: Its address; None for an account without one (a Telegram account's placeholder)
        telegram_id: Its Telegram user id; None without a Telegram login
    """
    account_id: UUID
    email: str | None
    telegram_id: int | None


@dataclass(frozen=True)
class CheckoutOrder:
    """
    One product bought with a method.

    Attributes:
        reference: Our id of the payment; the provider sends it back in its callbacks
        buyer: Who pays
        product: The product as it is sold
        price: Its price with the method
    """
    reference: UUID
    buyer: Buyer
    product: CatalogEntry
    price: ExternalPrice


@dataclass(frozen=True)
class CheckoutSession:
    """
    Attributes:
        payment_url: Where the buyer pays
        external_id: The provider's id of the payment, which its callbacks name
    """
    payment_url: str
    external_id: str


@dataclass(frozen=True)
class PaymentCallback:
    """A request a provider sent to the method's callback address, as it came: header names in lower case."""
    headers: Mapping[str, str]
    body: bytes


class PaymentOutcome(Enum):
    # Nothing is decided yet (the payment was made, the money is on its way): nothing changes.
    PENDING = "pending"
    # The money is credited: the period is granted.
    PAID = "paid"
    # The payment did not happen (declined, expired, stopped by the provider).
    NOT_PAID = "not_paid"
    # Part of the money went back; the rest stays credited.
    PARTIALLY_REFUNDED = "partially_refunded"
    # The provider holds the money while it reviews the payment.
    DISPUTED = "disputed"
    # All the money went back to the buyer.
    REFUNDED = "refunded"


@dataclass(frozen=True)
class PaymentNotice:
    """
    What a callback says about one payment.

    Attributes:
        external_id: The provider's id of the payment
        reference: Our id of the payment as the provider sent it back; None when it sent none
        outcome: What happened to it
        amount: The amount of the payment (not of a refund)
        currency: Its ISO 4217 currency
        refunded_amount: How much went back so far, in total, when the provider says so
    """
    external_id: str
    reference: UUID | None
    outcome: PaymentOutcome
    amount: float
    currency: str
    refunded_amount: float | None = None


class PaymentProvider(Protocol):
    """Takes the payments of a payment method (`paymentMethods` of the catalogue)."""

    async def checkout(self, order: CheckoutOrder) -> CheckoutSession:
        """
        Args:
            order: What is bought, by whom, at which price, under which reference

        Returns:
            Where the buyer pays, and the provider's id of the payment

        Raises:
            ApplicationError: When the provider did not make the payment
        """
        ...

    async def notice(self, callback: PaymentCallback) -> PaymentNotice:
        """
        Read a callback of the provider about a payment of the method.

        Args:
            callback: The request as it came

        Returns:
            What it says

        Raises:
            PaymentCallbackRefused: When the request is not the provider's, or cannot be read
        """
        ...
