"""The parts of a Telegram Bot API update the webhook reads. Everything else in an update is ignored."""
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from sdk.usecase import BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData


class _Part(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class UpdateUser(_Part):
    id: int
    is_bot: bool = False
    language_code: str | None = None
    username: str | None = None


class UpdateChat(_Part):
    id: int
    type: str = "private"


class SuccessfulPayment(_Part):
    currency: str
    total_amount: int
    invoice_payload: str
    telegram_payment_charge_id: str
    # A Stars subscription payment: the end of the period it pays,
    # whether it is a subscription payment, whether it is the first one.
    subscription_expiration_date: datetime | None = None
    is_recurring: bool = False
    is_first_recurring: bool = False


class RefundedPayment(_Part):
    currency: str
    total_amount: int
    invoice_payload: str
    telegram_payment_charge_id: str


class UpdateMessage(_Part):
    sender: UpdateUser | None = Field(default=None, alias="from")
    chat: UpdateChat
    text: str | None = None
    successful_payment: SuccessfulPayment | None = None
    refunded_payment: RefundedPayment | None = None


class PreCheckoutQuery(_Part):
    id: str
    sender: UpdateUser = Field(alias="from")
    currency: str
    total_amount: int
    invoice_payload: str


class CallbackQuery(_Part):
    """A press of a button of a bot message (an inline keyboard button with ``callback_data``)."""
    id: str
    sender: UpdateUser = Field(alias="from")
    data: str | None = None


class BotSubscriptionUpdated(_Part):
    """The renewal of a user's Stars subscription changed: "canceled", "active" (re-enabled) or "failed"."""
    user: UpdateUser
    invoice_payload: str
    state: str


class TelegramUpdate(_Part):
    update_id: int
    message: UpdateMessage | None = None
    pre_checkout_query: PreCheckoutQuery | None = None
    subscription: BotSubscriptionUpdated | None = None
    callback_query: CallbackQuery | None = None


class HandleTelegramUpdateRequest(BaseUseCaseRequest):
    update: dict = Field(description="The update, as Telegram posted it")


class Handled(StrEnum):
    """What an update was taken for."""
    IGNORED = "ignored"
    DUPLICATE = "duplicate"
    FAILED = "failed"
    MESSAGE = "message"
    START = "start"
    START_CODE_APPLIED = "start_code_applied"
    TERMS = "terms"
    SUPPORT = "support"
    PAYSUPPORT = "paysupport"
    PARTNER_INVITE = "partner_invite"
    PARTNER_SIGNUP = "partner_signup"
    PARTNER = "partner"
    PARTNER_WALLET = "partner_wallet"
    PARTNER_PAYOUT = "partner_payout"
    PARTNER_TERMS = "partner_terms"
    PLANS = "plans"
    PLANS_PRODUCT = "plans_product"
    PLANS_PAY = "plans_pay"
    PRE_CHECKOUT_OK = "pre_checkout_ok"
    PRE_CHECKOUT_REFUSED = "pre_checkout_refused"
    PAYMENT_GRANTED = "payment_granted"
    PAYMENT_PENDING = "payment_pending"
    PAYMENT_CHECKING = "payment_checking"
    PAYMENT_NOT_GRANTED = "payment_not_granted"
    PAYMENT_REFUNDED = "payment_refunded"
    SUBSCRIPTION_CANCELED = "subscription_canceled"
    SUBSCRIPTION_ACTIVE = "subscription_active"
    SUBSCRIPTION_FAILED = "subscription_failed"
    SUBSCRIPTION_UNKNOWN = "subscription_unknown"
    SUBSCRIPTION_NOT_APPLIED = "subscription_not_applied"
    REFUND_RECORDED = "refund_recorded"
    REFUND_NOT_APPLIED = "refund_not_applied"


class HandleTelegramUpdateResponse(BaseUseCaseResponseData):
    handled: Handled = Field(description="What the update was taken for (for logs and tests)")


class ConfigureTelegramBotRequest(BaseUseCaseRequest):
    drop_pending_updates: bool = Field(default=False, description="Discard the updates Telegram has queued")
    force_drop: bool = Field(
        default=False, description="Drop them even when some are queued (they may include payments)",
    )


class GetTelegramBotStatusRequest(BaseUseCaseRequest):
    pass


class TelegramBotStatusResponse(BaseUseCaseResponseData):
    expected_webhook_url: str = Field(description="Where this environment expects updates")
    webhook_url: str = Field(description="Where Telegram sends them now; empty when no webhook is set")
    is_registered: bool = Field(description="The two are the same")
    pending_update_count: int = 0
    last_error_date: int | None = None
    last_error_message: str | None = None
    allowed_updates: list[str] | None = None
    mini_app_url: str = Field(description="TELEGRAM_MINI_APP_URL; empty when not configured")
    menu_button_set: bool | None = Field(
        default=None, description="Setup only: whether the menu button was pointed at the Mini App"
    )
