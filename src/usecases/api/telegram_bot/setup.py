"""Registering the customer bot with Telegram: webhook, command menu, profile texts and menu button."""
import logging
from dataclasses import dataclass, field
from typing import Awaitable, Callable, NamedTuple, Self
from urllib.parse import urlsplit

from adapters.notifications.telegram_messages import TelegramNotice, notice_text
from adapters.telegram.alert import alert
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError, web_app_menu_button
from sdk.security.telegram_webhook_secret import is_usable_webhook_secret
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from sdk.web.public_url import public_base_url
from settings import Settings

from .constants import ALLOWED_UPDATES, BOT_LANGUAGES, COMMAND_MENU
from .models import ConfigureTelegramBotRequest, GetTelegramBotStatusRequest, TelegramBotStatusResponse

WEBHOOK_PATH = "/v1/telegram/webhook"

logger = logging.getLogger(__name__)


class WebhookTarget(NamedTuple):
    secret: str
    url: str


@dataclass
class BotSync:
    """What a sync set with Telegram; languages are codes, None for the default one."""
    webhook: bool = False
    name: bool = False
    menu_button: bool = False
    commands: list[str | None] = field(default_factory=list)
    descriptions: list[str | None] = field(default_factory=list)
    short_descriptions: list[str | None] = field(default_factory=list)

    def describe(self) -> str:
        parts: list[str] = []
        if self.webhook:
            parts.append("webhook")
        if self.name:
            parts.append("name")
        if self.menu_button:
            parts.append("menu button")
        for label, languages in (("commands", self.commands), ("description", self.descriptions),
                                 ("short description", self.short_descriptions)):
            if languages:
                parts.append(f"{label} ({', '.join(language or 'default' for language in languages)})")
        return ", ".join(parts)


def webhook_url() -> str:
    """Where Telegram is told to post updates: TELEGRAM_WEBHOOK_URL, else this environment's public API host."""
    if Settings.TELEGRAM_WEBHOOK_URL:
        return str(Settings.TELEGRAM_WEBHOOK_URL)
    return f"{public_base_url()}{WEBHOOK_PATH}"


class BaseTelegramBotSetupUseCase(BaseUseCase):

    @staticmethod
    def client() -> TelegramCustomerBotClient:
        if not Settings.TELEGRAM_CUSTOMER_BOT_TOKEN:
            raise ApplicationError(status=503, message="TELEGRAM_CUSTOMER_BOT_TOKEN is not configured")
        return TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)

    @staticmethod
    async def webhook_info(client: TelegramCustomerBotClient) -> dict:
        try:
            return await client.get_webhook_info()
        except TelegramDeliveryError as error:
            raise ApplicationError(status=502, message=f"Telegram did not answer getWebhookInfo ({error})")

    async def status(self, client: TelegramCustomerBotClient, menu_button_set: bool | None = None) -> TelegramBotStatusResponse:
        info: dict = await self.webhook_info(client)
        expected: str = webhook_url()
        return TelegramBotStatusResponse(
            expected_webhook_url=expected,
            webhook_url=str(info.get("url") or ""),
            is_registered=info.get("url") == expected,
            pending_update_count=int(info.get("pending_update_count") or 0),
            last_error_date=info.get("last_error_date"),
            last_error_message=info.get("last_error_message"),
            allowed_updates=info.get("allowed_updates"),
            mini_app_url=str(Settings.TELEGRAM_MINI_APP_URL or ""),
            menu_button_set=menu_button_set,
        )


class GetTelegramBotStatusUseCase(BaseTelegramBotSetupUseCase):
    """What Telegram has registered for the bot (``getWebhookInfo``), next to what this environment expects."""

    async def __execute__(
        self: Self,
        request: GetTelegramBotStatusRequest,
    ) -> BaseUseCaseResponse[TelegramBotStatusResponse]:
        client = self.client()
        try:
            return BaseUseCaseResponse(await self.status(client))
        finally:
            await client.close()


class ConfigureTelegramBotUseCase(BaseTelegramBotSetupUseCase):
    """Set the webhook, the command menu, the profile texts and the menu button, whatever Telegram has now."""

    async def __execute__(
        self: Self,
        request: ConfigureTelegramBotRequest,
    ) -> BaseUseCaseResponse[TelegramBotStatusResponse]:
        target: WebhookTarget = registration_target()
        client = self.client()
        try:
            if request.drop_pending_updates and not request.force_drop:
                await self.refuse_drop_while_queued(client)
            try:
                result: BotSync = await sync_bot(client, target, force=True,
                                                 drop_pending_updates=request.drop_pending_updates)
            except TelegramDeliveryError as error:
                raise ApplicationError(status=502, message=f"Telegram refused the setup ({error})")
            return BaseUseCaseResponse(await self.status(client, menu_button_set=result.menu_button))
        finally:
            await client.close()

    async def refuse_drop_while_queued(self, client: TelegramCustomerBotClient) -> None:
        """Queued updates can be paid charges: they are dropped only with ``force_drop``."""
        pending: int = int((await self.webhook_info(client)).get("pending_update_count") or 0)
        if pending > 0:
            raise ApplicationError(
                status=409,
                message=f"{pending} updates are queued and may include payments; "
                        f"not dropped (send force_drop=true to drop them anyway)",
            )


def registration_target() -> WebhookTarget:
    """
    The webhook secret and URL of this environment.

    Raises:
        ApplicationError: 503 when the secret is not usable or the URL not https
    """
    secret: str = str(Settings.TELEGRAM_WEBHOOK_SECRET or "")
    if not is_usable_webhook_secret(secret):
        raise ApplicationError(
            status=503,
            message="TELEGRAM_WEBHOOK_SECRET must be 32-256 characters of A-Z, a-z, 0-9, _ and -",
        )
    url: str = webhook_url()
    if not url.startswith("https://"):
        raise ApplicationError(status=503, message="The webhook URL must be https")
    return WebhookTarget(secret=secret, url=url)


def expected_commands(language: str | None) -> list[tuple[str, str]]:
    """The command menu in a language: (command, description) pairs, as getMyCommands reports them."""
    return [(command, notice_text(description, language)) for command, description in COMMAND_MENU.items()]


async def sync_bot(
        client: TelegramCustomerBotClient, target: WebhookTarget, force: bool, drop_pending_updates: bool = False,
) -> BotSync:
    """
    Make Telegram's registration of the bot what this environment expects.

    ``force`` (the admin call) sets everything. Without it (start-up), a webhook
    of another environment is left alone and nothing is set; otherwise the
    webhook is always set (Telegram never reports the secret back) and the rest
    only where it differs. The name is never forced: Telegram limits its changes.

    Raises:
        TelegramDeliveryError: If Telegram refused the webhook, the commands or the menu button
    """
    result = BotSync()
    if not force and await is_another_environments_webhook(client, target.url):
        return result
    await client.set_webhook(url=target.url, secret_token=target.secret, allowed_updates=ALLOWED_UPDATES,
                             drop_pending_updates=drop_pending_updates and force)
    result.webhook = True
    result.commands = await sync_commands(client, force)
    await sync_profile(client, force, result)
    result.menu_button = await sync_menu_button(client, force)
    return result


async def is_another_environments_webhook(client: TelegramCustomerBotClient, url: str) -> bool:
    """The bot's webhook points to a host that is not this environment's (logged at ERROR)."""
    current_url: str = str((await client.get_webhook_info()).get("url") or "")
    if not current_url or urlsplit(current_url).hostname in own_hosts():
        return False
    await alert(logger, "TELEGRAM_BOT_OTHER_ENVIRONMENT", "the bot's webhook points to another environment; left "
                "alone (POST /v1/admin/telegram/bot repoints it)", webhook=current_url, expected=url)
    return True


async def sync_commands(client: TelegramCustomerBotClient, force: bool) -> list[str | None]:
    """The languages whose command menu was set."""
    languages: list[str | None] = []
    for language in BOT_LANGUAGES:
        expected = expected_commands(language)
        if not force and await client.get_my_commands(language) == expected:
            continue
        await client.set_my_commands(expected, language_code=language)
        languages.append(language)
    return languages


async def sync_profile(client: TelegramCustomerBotClient, force: bool, result: BotSync) -> None:
    """The name, then both descriptions in every language; each on its own (a refusal is logged)."""
    result.name = await sync_name(client)
    for language in BOT_LANGUAGES:
        if await sync_text(client.get_description, client.set_description,
                           TelegramNotice.BOT_DESCRIPTION, language, force):
            result.descriptions.append(language)
        if await sync_text(client.get_short_description, client.set_short_description,
                           TelegramNotice.BOT_SHORT_DESCRIPTION, language, force):
            result.short_descriptions.append(language)


async def sync_name(client: TelegramCustomerBotClient) -> bool:
    """PRODUCT_NAME as the bot's name, set only when it differs (never forced: Telegram limits name changes)."""
    expected: str = str(Settings.PRODUCT_NAME or "")
    if not expected:
        return False
    try:
        if await client.get_name() == expected:
            return False
        await client.set_name(expected)
    except TelegramDeliveryError as error:
        logger.warning("telegram bot: name not set: %s", error)
        return False
    return True


async def sync_text(
        read: Callable[[str | None], Awaitable[str]],
        write: Callable[[str, str | None], Awaitable[None]],
        notice: TelegramNotice,
        language: str | None,
        force: bool,
) -> bool:
    """Set one profile text in one language when forced or when Telegram has another one."""
    expected: str = notice_text(notice, language)
    try:
        if not force and await read(language) == expected:
            return False
        await write(expected, language)
    except TelegramDeliveryError as error:
        logger.warning("telegram bot: %s (%s) not set: %s", notice.value, language or "default", error)
        return False
    return True


async def sync_menu_button(client: TelegramCustomerBotClient, force: bool) -> bool:
    if not Settings.TELEGRAM_MINI_APP_URL:
        return False
    text: str = str(Settings.PRODUCT_NAME)
    url: str = str(Settings.TELEGRAM_MINI_APP_URL)
    if not force and await client.get_chat_menu_button() == web_app_menu_button(text, url):
        return False
    await client.set_menu_button_web_app(text, url)
    return True


def own_hosts() -> set[str]:
    """The hosts this environment declares as its own: those of TELEGRAM_WEBHOOK_URL and SUBSCRIPTION_BASE_URL."""
    hosts: set[str] = set()
    for value in (Settings.TELEGRAM_WEBHOOK_URL, Settings.SUBSCRIPTION_BASE_URL):
        host: str | None = urlsplit(str(value)).hostname if value else None
        if host:
            hosts.add(host)
    return hosts


def startup_target() -> WebhookTarget | None:
    """The webhook target when this environment can register the bot at start-up; None (logged) when not."""
    try:
        target: WebhookTarget = registration_target()
    except ApplicationError as error:
        logger.warning("telegram bot not registered at start-up: %s", error.message)
        return None
    if urlsplit(target.url).hostname not in own_hosts():
        logger.warning("telegram bot not registered at start-up: the webhook host of %s is not this environment's "
                       "(set SUBSCRIPTION_BASE_URL or TELEGRAM_WEBHOOK_URL)", target.url)
        return None
    return target


async def is_expected_bot(client: TelegramCustomerBotClient) -> bool:
    """The token is the bot TELEGRAM_CUSTOMER_BOT_USERNAME names, when it names one (logged at ERROR when not)."""
    expected: str = str(Settings.TELEGRAM_CUSTOMER_BOT_USERNAME or "").lstrip("@").lower()
    if not expected:
        return True
    bot_name: str = str((await client.get_me()).get("username") or "").lower()
    if bot_name == expected:
        return True
    await alert(logger, "TELEGRAM_BOT_OTHER_BOT", "the token is another bot than this environment expects; "
                "nothing registered", bot=f"@{bot_name}", expected=f"@{expected}")
    return False


async def ensure_bot_registered() -> BotSync:
    """At start-up: ``sync_bot`` without force, never dropping queued updates. Never raises."""
    target: WebhookTarget | None = startup_target() if Settings.TELEGRAM_CUSTOMER_BOT_TOKEN else None
    if target is None:
        return BotSync()
    client = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
    try:
        if not await is_expected_bot(client):
            return BotSync()
        result: BotSync = await sync_bot(client, target, force=False)
    except Exception as e:  # noqa
        logger.warning("telegram bot registration at start-up failed (%s)", type(e).__name__)
        return BotSync()
    finally:
        await client.close()
    if result.describe():
        logger.warning("telegram bot registration updated at start-up: %s", result.describe())
    else:
        logger.info("telegram bot registration matches this environment")
    return result
