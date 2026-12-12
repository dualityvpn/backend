from datetime import datetime
from uuid import UUID

from pydantic import Field

from model.payments.telegram_stars import STARS_CURRENCY
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData, BaseUseCaseResponseRootData


class ListStarsProductsRequest(BaseUseCaseRequest):
    user_id: UUID | None = Field(default=None, description="The buyer's account: its follower discount is shown")


class StarsProduct(BaseUseCaseResponseData):
    product_id: str = Field(description="duality-config product id; the invoice payload")
    access_level: str
    period_days: int = Field(description="Days of access one purchase gives")
    price_stars: int = Field(description="Invoice amount in Telegram Stars (currency XTR)")
    offer_price_stars: int | None = Field(
        default=None, description="The account's first purchase at a partner follower's discount: the invoice "
                                  "amount, paid once (no renewal); null: no discount"
    )
    currency: str = STARS_CURRENCY


class ListStarsProductsResponse(BaseUseCaseResponseRootData):
    root: list[StarsProduct]


class StarsPurchase(BaseUseCaseRequest):
    """A purchase as Telegram reports it (pre-checkout query or successful payment)."""
    telegram_id: int = Field(gt=0, description="Telegram user id of the payer")
    invoice_payload: str = Field(description="invoice_payload, exactly as Telegram reported it")
    total_amount: int = Field(description="Amount Telegram reports, in Stars")
    currency: str = Field(default=STARS_CURRENCY, description="Currency Telegram reports; must be XTR")


class PrecheckStarsPaymentRequest(StarsPurchase):
    pass


class PrecheckStarsPaymentResponse(BaseUseCaseResponseData):
    ok: bool = Field(description="Whether the bot should confirm the pre-checkout query")
    reason: str | None = Field(default=None, description="Machine-readable reason of a refusal")
    message: str | None = Field(default=None, description="Text for the user, in their language")


class GrantStarsPaymentRequest(StarsPurchase):
    telegram_payment_charge_id: str = Field(min_length=1, description="SuccessfulPayment.telegram_payment_charge_id")
    is_recurring: bool = Field(default=False, description="SuccessfulPayment.is_recurring: a subscription payment")
    is_first_recurring: bool = Field(default=False, description="SuccessfulPayment.is_first_recurring")
    subscription_expiration_date: datetime | None = Field(
        default=None, description="SuccessfulPayment.subscription_expiration_date: end of the period it pays"
    )


class CreateStarsInvoiceRequest(BaseUseCaseRequest):
    token: Token
    product_id: str = Field(description="duality-config product id, from the price list")


class CreateStarsInvoiceResponse(PrecheckStarsPaymentResponse):
    """``ok`` with the link, or the refusal exactly as precheck words it."""
    invoice_link: str | None = Field(default=None, description="Link for Telegram.WebApp.openInvoice; null when refused")


class GrantStarsPaymentResponse(BaseUseCaseResponseData):
    payment_id: UUID
    user_id: UUID | None
    already_processed: bool = Field(description="This charge was registered by an earlier request")
    pending: bool = Field(default=False, description="Recorded, not registered in Adapty yet: the sweep retries")
    needs_review: bool = Field(
        default=False, description="Pending because Adapty refused it: a person sorts it out, the sweep does not retry"
    )
    access_until: datetime | None = Field(
        default=None, description="Expiry of the access level Adapty reported for the purchase, when it did"
    )
