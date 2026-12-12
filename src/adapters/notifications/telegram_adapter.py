"""Messages to customers through the customer Telegram bot (Bot API, sendMessage)."""
from uuid import UUID

from pydantic import BaseModel

from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError


class TelegramMessage(BaseModel):
    account: UUID
    chat_id: int
    text: str
    reply_markup: dict | None = None


class TelegramRecipientUnavailable(Exception):
    """The user cannot be written to (blocked the bot, never started it); retrying is pointless."""


class TelegramNotificationsAdapter(TelegramCustomerBotClient):
    """Sends a message to a Telegram user as the customer bot."""

    # Bot API answers these when the chat cannot be written to at all.
    RECIPIENT_UNAVAILABLE_STATUSES = (400, 403)

    async def send(self, message: TelegramMessage) -> None:
        """
        Raises:
            TelegramRecipientUnavailable: If the user cannot be written to
            TelegramDeliveryError: If Telegram could not be reached or refused for another reason
        """
        try:
            await self.send_message(chat_id=message.chat_id, text=message.text, reply_markup=message.reply_markup)
        except TelegramDeliveryError as error:
            if error.status in self.RECIPIENT_UNAVAILABLE_STATUSES:
                raise TelegramRecipientUnavailable(f"status={error.status}") from None
            raise
