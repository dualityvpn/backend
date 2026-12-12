"""Returning a Stars payment we will never deliver (Telegram's terms for bots, 6.2.1)."""
import logging

from adapters.notifications.telegram_messages import TelegramNotice, notice_text
from adapters.telegram.alert import alert
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from model.account import UserAccount
from model.payments.telegram_stars import StarsPaymentStatus, TelegramStarsPayment
from settings import Settings
from usecases.api.auth.telegram_auth.base import BaseTelegramAuthUseCase
from usecases.api.telegram_bot.notices import queue

from . import payments
from .exceptions import PurchaseRefusal
from .renewal import stop_renewal

logger = logging.getLogger(__name__)

# Rejections that are final: the charge can never be delivered.
FINAL_REFUSALS = frozenset({
    PurchaseRefusal.NO_ACCOUNT,
    PurchaseRefusal.OTHER_ACCOUNT,
    PurchaseRefusal.PAYLOAD_MISMATCH,
    PurchaseRefusal.AMOUNT_MISMATCH,
    PurchaseRefusal.CHARGE_MISMATCH,
})
DELIVERED_OR_CLOSED = frozenset({StarsPaymentStatus.APPLIED, StarsPaymentStatus.REFUNDED, StarsPaymentStatus.VOID})
# Telegram's answer to a refund of a charge it already returned.
ALREADY_REFUNDED = "CHARGE_ALREADY_REFUNDED"


async def refund_in_telegram(payment: TelegramStarsPayment) -> bool:
    """
    ``refundStarPayment`` for the charge; True when the Stars are back with the payer (now or before).
    A failure is alerted (``STARS_REFUND_FAILED``), never retried.
    """
    client = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
    try:
        await client.refund_star_payment(payment.telegram_id, payment.telegram_payment_charge_id)
    except TelegramDeliveryError as error:
        if ALREADY_REFUNDED in error.description:
            return True
        await alert(logger, "STARS_REFUND_FAILED", "telegram stars: the Stars could not be returned; "
                    "refund by hand", charge=payment.telegram_payment_charge_id,
                    error=error)
        return False
    finally:
        await client.close()
    return True


async def refund_undeliverable(payment: TelegramStarsPayment, refusal: PurchaseRefusal) -> bool:
    """
    Return a rejected charge whose refusal is final, tell the payer, and stop its renewal.

    Returns:
        True when the charge is now REFUNDED
    """
    if refusal not in FINAL_REFUSALS:
        return False
    if payment.status in DELIVERED_OR_CLOSED:
        # A charge delivered (a re-report with other data) or already closed is left as it is.
        return False
    if not await refund_in_telegram(payment):
        return False
    await payments.mark_closed(payment, StarsPaymentStatus.REFUNDED)
    await tell_refunded(payment)
    if payment.is_recurring:
        await stop_renewal(payment.telegram_id, payment.invoice_payload, reason="refunded_undeliverable")
    return True


async def tell_refunded(payment: TelegramStarsPayment) -> None:
    """The payer is told the Stars are back, in the language of their account (current or former)."""
    user: UserAccount | None = await BaseTelegramAuthUseCase.find_user_by_telegram_id(payment.telegram_id)
    if user is None:
        user = await BaseTelegramAuthUseCase.find_deactivated_account(payment.telegram_id)
    language_code: str | None = user.language_code if user else None
    await queue(payment.user_id or payment.uuid, payment.telegram_id,
                notice_text(TelegramNotice.BOT_PAYMENT_REFUNDED, language_code))
