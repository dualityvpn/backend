from enum import Enum

from adapters.notifications.telegram_messages import TelegramNotice
from model.payments.telegram_stars import StarsPaymentStatus, TelegramStarsPayment
from sdk.usecase import ApplicationError


class PurchaseRefusal(Enum):
    """Why a Stars purchase is refused. The value is the machine-readable ``reason``."""
    UNSUPPORTED_CURRENCY = "unsupported_currency"
    INVALID_PAYLOAD = "invalid_payload"
    PAYLOAD_MISMATCH = "payload_mismatch"
    UNKNOWN_PRODUCT = "unknown_product"
    AMOUNT_MISMATCH = "amount_mismatch"
    NO_ACCOUNT = "no_account"
    ACCOUNT_SUSPENDED = "account_suspended"
    POLICIES_NOT_ACCEPTED = "policies_not_accepted"
    LIFETIME = "lifetime"
    ALREADY_SUBSCRIBED = "already_subscribed"
    # The account's subscription is a Stars one: it renews by itself.
    STARS_SUBSCRIBED = "stars_subscribed"
    # It was cancelled in Telegram, and ends more than RENEW_WINDOW from now.
    STARS_CANCELLED = "stars_cancelled"
    # A Stars subscription of this user or account still runs and renews (or is being paid).
    STARS_SUBSCRIPTION_OPEN = "stars_subscription_open"
    # A one-off invoice at a partner follower's discount, for an account that no longer holds the discount.
    OFFER_ENDED = "offer_ended"
    # The invoice was paid already: every invoice link is for one payment.
    INVOICE_ALREADY_PAID = "invoice_already_paid"
    # Only at the grant: the same charge reported again with other data.
    CHARGE_MISMATCH = "charge_mismatch"
    # Only at the grant: the charge was refunded or voided.
    CHARGE_CLOSED = "charge_closed"
    # Only at the grant: the charge is on file for an account that is not the payer's.
    OTHER_ACCOUNT = "other_account"


# What the user is told for each refusal; PURCHASE_UNAVAILABLE for the rest.
REFUSAL_NOTICE: dict[PurchaseRefusal, TelegramNotice] = {
    PurchaseRefusal.LIFETIME: TelegramNotice.PURCHASE_LIFETIME,
    PurchaseRefusal.ALREADY_SUBSCRIBED: TelegramNotice.PURCHASE_ALREADY_SUBSCRIBED,
    PurchaseRefusal.STARS_SUBSCRIBED: TelegramNotice.PURCHASE_STARS_SUBSCRIBED,
    PurchaseRefusal.STARS_SUBSCRIPTION_OPEN: TelegramNotice.PURCHASE_STARS_SUBSCRIBED,
    PurchaseRefusal.STARS_CANCELLED: TelegramNotice.PURCHASE_STARS_CANCELLED,
    PurchaseRefusal.POLICIES_NOT_ACCEPTED: TelegramNotice.PURCHASE_POLICIES,
}


class TelegramStarsException(ApplicationError):
    code = 14100


class GrantRefused(TelegramStarsException):
    """A recorded charge that is not granted. ``data`` carries the reason and the payment id."""
    code = 14101

    def __init__(self, refusal: PurchaseRefusal, payment: TelegramStarsPayment) -> None:
        super().__init__(
            status=409,
            message=f"Payment recorded but not granted: {refusal.value}",
            data={
                "reason": refusal.value,
                "payment_id": str(payment.uuid),
                "refunded": payment.status == StarsPaymentStatus.REFUNDED,
            },
        )


class NoAccountYet(TelegramStarsException):
    """The payer has no active account (yet): the charge stays PENDING for the sweep."""
    status = 503
    code = 14102
    message = "No account for this Telegram user yet"
