"""Constants of the customer bot."""
from adapters.notifications.telegram_messages import TelegramNotice

# The update types the webhook is registered for (setWebhook allowed_updates).
ALLOWED_UPDATES = ["message", "pre_checkout_query", "subscription", "callback_query"]
# The bot's command menu (setMyCommands): command -> its description, in menu order.
COMMAND_MENU: dict[str, TelegramNotice] = {
    "start": TelegramNotice.COMMAND_START,
    "plans": TelegramNotice.COMMAND_PLANS,
    "terms": TelegramNotice.COMMAND_TERMS,
    "support": TelegramNotice.COMMAND_SUPPORT,
    "paysupport": TelegramNotice.COMMAND_PAYSUPPORT,
}
# The bot's languages: English by default, Russian, Spanish and Portuguese for those users.
BOT_LANGUAGES = (None, "ru", "es", "pt")
