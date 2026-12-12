from datetime import datetime, UTC
from enum import Enum
from uuid import UUID, uuid4

from pydantic import Field

from sdk.domain import BaseDomain

# Currency code of Telegram Stars in the Bot API.
STARS_CURRENCY = "XTR"
# The purchase type a charge is registered in Adapty with: one period of a subscription.
ADAPTY_SUBSCRIPTION = "subscription"


class StarsPaymentStatus(Enum):
    # Recorded, not registered in Adapty yet. Every charge is PENDING from the
    # moment it is first reported; the webhook registers it at once when it can,
    # the sweep otherwise.
    PENDING = "PENDING"
    # Registered in Adapty as a transaction of the custom store `telegram_stars`.
    APPLIED = "APPLIED"
    # Recorded for the money trail, nothing granted: see `reject_reason`.
    REJECTED = "REJECTED"
    # The money went back to the user (REFUNDED) or the purchase was taken back
    # by hand (VOID); the refund is registered in Adapty.
    REFUNDED = "REFUNDED"
    VOID = "VOID"


class TelegramStarsPayment(BaseDomain):
    """One successful Telegram Stars payment, as the customer bot reported it."""

    @classmethod
    def identity(cls) -> str:
        return "telegram_stars_payments"

    uuid: UUID = Field(default_factory=uuid4)
    # Telegram's id of the payment: the idempotency key, and what a refund needs.
    telegram_payment_charge_id: str
    # None for a charge whose payer had no account when it was reported.
    user_id: UUID | None = None
    telegram_id: int
    product_id: str = Field(description="duality-config product id")
    invoice_payload: str | None = Field(default=None, description="The invoice payload Telegram reported")
    amount_stars: int
    currency: str = STARS_CURRENCY
    status: StarsPaymentStatus = StarsPaymentStatus.PENDING
    reject_reason: str | None = None

    # The id Adapty knows the transaction by (the charge id, hashed when too long).
    adapty_transaction_id: str | None = None
    # The end of the period the charge was registered with.
    # access_confirmed: Adapty's answer had that access level active (only then is the payer told the date).
    access_until: datetime | None = None
    access_confirmed: bool = False

    # From Telegram: a subscription payment, the first one, and the end of the period it pays.
    is_recurring: bool = False
    is_first_recurring: bool = False
    subscription_expires_at: datetime | None = None
    # The subscription's first payment (this charge itself for the first one): Adapty knows the subscription by it.
    original_charge_id: str | None = None
    originally_purchased_at: datetime | None = None
    # ADAPTY_SUBSCRIPTION once registered; None for a legacy one-time charge.
    adapty_purchase_type: str | None = None
    renews: bool | None = None
    # Adapty refused the transaction (a product or store not set up): the sweep leaves the charge PENDING.
    adapty_refused: str | None = None

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # created_at as Unix time, for the sweep's range query on PENDING charges.
    created_ts: int = Field(default_factory=lambda: int(datetime.now(UTC).timestamp()))
    # Set when the sweep raised the alarm about a charge that stays PENDING.
    pending_alerted: bool = False
    applied_at: datetime | None = None

    @property
    def is_subscription_period(self) -> bool:
        return self.adapty_purchase_type == ADAPTY_SUBSCRIPTION

    @property
    def will_renew(self) -> bool:
        """A subscription period whose renewal is not cancelled in Telegram."""
        return self.is_subscription_period and bool(self.renews)
