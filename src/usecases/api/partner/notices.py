"""What the customer bot tells a partner outside a conversation: a payout paid or rejected."""
import logging
from decimal import Decimal

from adapters.notifications.telegram_messages import TelegramNotice, notice_text
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from model.partner import Partner
from settings import Settings

logger = logging.getLogger(__name__)


def amount_text(amount: Decimal | float) -> str:
    return f"{amount:.2f} USD"


async def tell_partner(partner: Partner, notice: TelegramNotice, **params: str) -> bool:
    """
    Send ``notice`` to the partner's Telegram account as the customer bot. Never raises; False when not sent, and
    for a partner whose account has no Telegram login.
    """
    if partner.telegram_id is None:
        return False
    bot = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
    try:
        await bot.send_message(chat_id=partner.telegram_id, text=notice_text(notice, partner.language_code, **params))
        return True
    except TelegramDeliveryError as error:
        logger.warning("Partner of %s not told (%s)", partner.campaign_id, error)
        return False
    finally:
        await bot.close()
