"""Bot API client of the customer Telegram bot (not the admin herald/officer bots next to it)."""
import asyncio
import logging

import httpx

from sdk.security.telegram_log_redaction import install_bot_token_redaction
from model.payments.telegram_stars import STARS_CURRENCY

# httpx logs the URL of every request, and every URL of this client contains the bot token.
install_bot_token_redaction()


class TelegramDeliveryError(Exception):
    """The Bot API call did not succeed; trying again may help."""

    # HTTP status of Telegram's refusal; None when Telegram was not reached.
    status: int | None = None
    # Telegram's description of the refusal (it never contains the token).
    description: str = ""


def language_body(language_code: str | None) -> dict:
    """The ``language_code`` field of a request; none for the default language."""
    return {"language_code": language_code} if language_code else {}


def web_app_menu_button(text: str, url: str) -> dict:
    """The ``MenuButtonWebApp`` that opens a Mini App: what is set, and what ``getChatMenuButton`` reports."""
    return {"type": "web_app", "text": text, "web_app": {"url": url}}


class TelegramCustomerBotClient:
    """
    Calls the Bot API as the customer bot.

    The bot token is part of every request URL. Nothing here logs a URL or the
    text of an httpx exception, the errors it raises carry only the kind of
    failure, and the HTTP client's own request log has the token removed
    (``telegram_log_redaction``), so the token cannot reach a log or a response.
    """

    BASE_URL = "https://api.telegram.org"
    DEFAULT_TIMEOUT = 10.0

    def __init__(self, bot_token: str):
        """
        Args:
            bot_token: Bot API token of the customer bot
        """
        self.bot_token = bot_token
        self.logger = logging.getLogger(__name__)
        self._http_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT)
        return self._http_client

    async def close(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()

    async def call(self, method: str, payload: dict) -> httpx.Response:
        """
        POST one Bot API method.

        Args:
            method: Bot API method name, e.g. "sendMessage"
            payload: JSON body

        Returns:
            Telegram's response, whatever its status

        Raises:
            TelegramDeliveryError: If the token is not configured or Telegram could not be reached
        """
        if not self.bot_token:
            raise TelegramDeliveryError("customer bot token is not configured")
        client = await self._get_client()
        try:
            return await client.post(f"{self.BASE_URL}/bot{self.bot_token}/{method}", json=payload)
        except httpx.HTTPError as error:
            # "from None": the original exception's text contains the request URL.
            raise TelegramDeliveryError(type(error).__name__) from None

    async def request(self, method: str, payload: dict, timeout: float | None = None) -> dict | bool | str:
        """
        Call a Bot API method and return its ``result``.

        Args:
            method: Bot API method name
            payload: JSON body
            timeout: Seconds to wait instead of ``DEFAULT_TIMEOUT``

        Returns:
            The ``result`` field of Telegram's answer

        Raises:
            TelegramDeliveryError: If Telegram could not be reached, did not
                answer in time, or refused; ``status`` holds the HTTP status of a refusal
        """
        try:
            response = await asyncio.wait_for(self.call(method, payload), timeout=timeout or self.DEFAULT_TIMEOUT)
        except asyncio.TimeoutError:
            raise TelegramDeliveryError("timeout") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        accepted: bool = response.status_code == 200 and bool(body.get("ok"))
        if not accepted:
            # Telegram's own description never contains the token.
            description = str(body.get("description", ""))[:200]
            self.logger.warning("%s refused: status=%s, %s", method, response.status_code, description)
            error = TelegramDeliveryError(f"status={response.status_code}")
            error.status = response.status_code
            error.description = description
            raise error
        return body.get("result")

    async def request_dict(self, method: str, payload: dict) -> dict:
        """``request`` for a method whose ``result`` is an object; {} when it is not one."""
        result = await self.request(method, payload)
        return result if isinstance(result, dict) else {}

    async def send_message(
            self,
            chat_id: int,
            text: str,
            reply_markup: dict | None = None,
            timeout: float | None = None,
    ) -> None:
        """
        Send a message (Bot API ``sendMessage``, ``parse_mode`` HTML: the texts of
        ``telegram_messages`` use ``<b>`` and ``<a>``, their values are escaped).

        Args:
            chat_id: The user's Telegram id (a private chat with the bot)
            text: Message text
            reply_markup: Inline keyboard, when the message carries buttons
            timeout: Seconds to wait instead of ``DEFAULT_TIMEOUT``

        Raises:
            TelegramDeliveryError: If the message was not accepted
        """
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        await self.request("sendMessage", payload, timeout=timeout)

    async def answer_pre_checkout_query(
            self,
            query_id: str,
            ok: bool,
            error_message: str | None = None,
            timeout: float | None = None,
    ) -> None:
        """
        Answer a pre-checkout query (Bot API ``answerPreCheckoutQuery``). Telegram
        waits 10 seconds for it.

        Args:
            query_id: ``PreCheckoutQuery.id``
            ok: Whether the payment may proceed
            error_message: Shown to the user when ``ok`` is false
            timeout: Seconds to wait instead of ``DEFAULT_TIMEOUT``
        """
        payload: dict = {"pre_checkout_query_id": query_id, "ok": ok}
        if not ok:
            payload["error_message"] = error_message or ""
        await self.request("answerPreCheckoutQuery", payload, timeout=timeout)

    async def answer_callback_query(self, query_id: str, timeout: float | None = None) -> None:
        """
        Answer a button press (Bot API ``answerCallbackQuery``), so the client stops showing it as in progress.

        Args:
            query_id: ``CallbackQuery.id``
            timeout: Seconds to wait instead of ``DEFAULT_TIMEOUT``
        """
        await self.request("answerCallbackQuery", {"callback_query_id": query_id}, timeout=timeout)

    async def set_webhook(
            self,
            url: str,
            secret_token: str,
            allowed_updates: list[str],
            drop_pending_updates: bool = False,
    ) -> None:
        """
        Point the bot's updates at ``url`` (Bot API ``setWebhook``).

        Args:
            url: HTTPS URL Telegram posts updates to
            secret_token: Sent back by Telegram in ``X-Telegram-Bot-Api-Secret-Token``
            allowed_updates: Update types to deliver
            drop_pending_updates: Discard updates queued so far
        """
        await self.request("setWebhook", {
            "url": url,
            "secret_token": secret_token,
            "allowed_updates": allowed_updates,
            "drop_pending_updates": drop_pending_updates,
        })

    async def get_webhook_info(self) -> dict:
        """The bot's current webhook (Bot API ``getWebhookInfo``): url, pending updates, last error."""
        return await self.request_dict("getWebhookInfo", {})

    async def set_menu_button_web_app(self, text: str, url: str) -> None:
        """
        Make the bot's menu button open a Mini App, for every private chat
        (Bot API ``setChatMenuButton`` without a chat id).

        Args:
            text: Button caption
            url: HTTPS URL of the Mini App
        """
        await self.request("setChatMenuButton", {"menu_button": web_app_menu_button(text, url)})

    async def get_me(self) -> dict:
        """The bot itself (Bot API ``getMe``): id, username, ..."""
        return await self.request_dict("getMe", {})

    async def edit_user_star_subscription(self, user_id: int, telegram_payment_charge_id: str,
                                          is_canceled: bool) -> None:
        """
        Cancel (or re-enable) the renewal of a user's Telegram Stars subscription
        (Bot API ``editUserStarSubscription``); the current period stays paid.
        """
        await self.request("editUserStarSubscription", {
            "user_id": user_id, "telegram_payment_charge_id": telegram_payment_charge_id, "is_canceled": is_canceled,
        })

    async def refund_star_payment(self, user_id: int, telegram_payment_charge_id: str) -> None:
        """Return a Stars payment to the user in full (Bot API ``refundStarPayment``)."""
        await self.request("refundStarPayment", {
            "user_id": user_id, "telegram_payment_charge_id": telegram_payment_charge_id,
        })

    async def get_chat_menu_button(self) -> dict:
        """The bot's default menu button (Bot API ``getChatMenuButton`` without a chat id)."""
        return await self.request_dict("getChatMenuButton", {})

    async def get_my_commands(self, language_code: str | None = None) -> list[tuple[str, str]]:
        """The bot's command menu for one language or the default (Bot API ``getMyCommands``)."""
        result = await self.request("getMyCommands", language_body(language_code))
        if not isinstance(result, list):
            return []
        return [(command.get("command"), command.get("description")) for command in result]

    async def get_name(self) -> str:
        """The bot's default name (Bot API ``getMyName``)."""
        return str((await self.request_dict("getMyName", {})).get("name") or "")

    async def set_name(self, name: str) -> None:
        """Set the bot's default name (Bot API ``setMyName``). Telegram limits how often it may change."""
        await self.request("setMyName", {"name": name})

    async def get_description(self, language_code: str | None = None) -> str:
        """The text of an empty chat with the bot, for one language or the default (``getMyDescription``)."""
        result: dict = await self.request_dict("getMyDescription", language_body(language_code))
        return str(result.get("description") or "")

    async def set_description(self, text: str, language_code: str | None = None) -> None:
        """Set the text of an empty chat with the bot (``setMyDescription``)."""
        await self.request("setMyDescription", {"description": text, **language_body(language_code)})

    async def get_short_description(self, language_code: str | None = None) -> str:
        """The bot's profile "About" text, for one language or the default (``getMyShortDescription``)."""
        result: dict = await self.request_dict("getMyShortDescription", language_body(language_code))
        return str(result.get("short_description") or "")

    async def set_short_description(self, text: str, language_code: str | None = None) -> None:
        """Set the bot's profile "About" text (``setMyShortDescription``)."""
        await self.request("setMyShortDescription", {"short_description": text, **language_body(language_code)})

    async def set_my_commands(self, commands: list[tuple[str, str]], language_code: str | None = None) -> None:
        """
        The bot's command menu (Bot API ``setMyCommands``), for one language or the default.

        Args:
            commands: (command without the slash, description) in menu order
            language_code: Two-letter code; None for users of any other language
        """
        await self.request("setMyCommands", {
            "commands": [{"command": command, "description": description} for command, description in commands],
            **language_body(language_code),
        })

    async def create_invoice_link(
            self,
            title: str,
            description: str,
            payload: str,
            price_stars: int,
            price_label: str,
            subscription_period: int | None = None,
    ) -> str:
        """
        Create a Telegram Stars invoice link (Bot API ``createInvoiceLink``).

        Args:
            title: Product name, 1-32 characters
            description: Product description, 1-255 characters
            payload: Invoice payload Telegram hands back with the payment, 1-128 bytes
            price_stars: Amount in Stars
            price_label: Label of the single price line
            subscription_period: Seconds between payments for a Stars subscription
                (Telegram allows only 2592000, 30 days); a one-off invoice without it

        Returns:
            The link to open with ``Telegram.WebApp.openInvoice``

        Raises:
            TelegramDeliveryError: If Telegram could not be reached or refused
        """
        body = {
            "title": title,
            "description": description,
            "payload": payload,
            "provider_token": "",   # empty for Telegram Stars
            "currency": STARS_CURRENCY,
            "prices": [{"label": price_label, "amount": price_stars}],
        }
        if subscription_period is not None:
            body["subscription_period"] = subscription_period
        link = await self.request("createInvoiceLink", body)
        if not isinstance(link, str) or not link:
            raise TelegramDeliveryError("no link in the answer")
        return link
