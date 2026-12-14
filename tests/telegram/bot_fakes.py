"""What the bot, account and invoice tests share: the webhook driven with updates, the Bot API, the account use cases."""
import json
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx

from adapters.telegram.customer_bot import TelegramCustomerBotClient
from model.account import UserAccount
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.code.models import RedeemCodeRequest, RedeemCodeResponse, ReferralApplied
from usecases.api.referral.exceptions import InvalidReferralCode
from usecases.api.subscription.telegram_stars import purchase as stars_purchase
from usecases.api.subscription.telegram_stars.models import CreateStarsInvoiceRequest
from usecases.api.subscription.telegram_stars.purchase import CreateStarsInvoiceUseCase
from usecases.api.telegram_bot import setup, webhook
from usecases.api.telegram_bot.constants import ALLOWED_UPDATES
from usecases.api.telegram_bot.models import HandleTelegramUpdateRequest
from usecases.api.telegram_bot.webhook import HandleTelegramUpdateUseCase

from tests.fakes.catalog import STARS_PRODUCT
from tests.telegram.telegram_fakes import (
    BOT_TOKEN,
    MINI_APP_URL,
    STARS_PRICE,
    TELEGRAM_ID,
    WEBHOOK_SECRET,
    FakeUserStorage,
    access_token,
    stars_environment,
)
from tests.fakes.locks import FakeLock
from tests.fakes.redis import FakeRedis
from model.account.account import telegram_placeholder_email

LINK = "https://t.me/$AbCdEf-invoice"


class FakeCodeField:
    """
    The "Enter a code" use case behind ``/start <code>``: a code in ``known`` (upper case) is applied, any other is
    refused as unknown. ``entered`` holds every (account, code) it was given.
    """

    def __init__(self):
        self.known: set[str] = set()
        self.entered: list[tuple] = []

    def __call__(self) -> "FakeCodeField":
        return self

    async def execute(self, request: RedeemCodeRequest) -> BaseUseCaseResponse:
        self.entered.append((request.user_id, request.code))
        if request.code.upper() not in self.known:
            response = BaseUseCaseResponse()
            response.add_error(InvalidReferralCode())
            return response
        return BaseUseCaseResponse(RedeemCodeResponse(redeemed=ReferralApplied(
            success=True, referrer_package_id="", referred_package_id="bandwidth.example", referrer_id=str(uuid4()))))

AUTH = "usecases.api.auth.telegram_auth.base"
_update_ids = iter(range(1000, 10_000))


@contextmanager
def bot_environment(user=None, mini_app_url: str = MINI_APP_URL):
    """stars_environment plus what the webhook itself touches."""
    with stars_environment(user) as env, ExitStack() as stack:
        bot = MagicMock()
        bot.send_message = AsyncMock()
        bot.answer_pre_checkout_query = AsyncMock()
        bot.answer_callback_query = AsyncMock()
        bot.close = AsyncMock()
        redis = FakeRedis()
        stack.enter_context(patch.object(webhook, "TelegramCustomerBotClient", MagicMock(return_value=bot)))
        stack.enter_context(patch.object(webhook, "cache_storage", return_value=redis))
        stack.enter_context(patch.object(webhook.Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", BOT_TOKEN))
        stack.enter_context(patch.object(webhook.Settings, "TELEGRAM_MINI_APP_URL", mini_app_url))
        # the account use case behind /start
        stack.enter_context(patch(f"{AUTH}.get_user_storage", return_value=env.accounts))
        stack.enter_context(patch(f"{AUTH}.DMELock", FakeLock.factory()))
        stack.enter_context(patch(f"{AUTH}.get_herald", return_value=env.herald))
        auth_settings = stack.enter_context(patch(f"{AUTH}.Settings"))
        auth_settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False
        stack.enter_context(patch("usecases.api.auth.base.BaseAuthUseCase.account_registered", new=AsyncMock()))
        code_field = FakeCodeField()
        stack.enter_context(patch.object(webhook, "RedeemCodeUseCase", code_field))
        env.bot, env.redis, env.code_field = bot, redis, code_field
        yield env


def sender(language: str = "ru", telegram_id: int = TELEGRAM_ID) -> dict:
    return {"id": telegram_id, "is_bot": False, "first_name": "T", "language_code": language}


def message_update(text: str | None = None, language: str = "ru", chat_type: str = "private", **extra) -> dict:
    message = {"message_id": 7, "date": 1, "chat": {"id": TELEGRAM_ID, "type": chat_type}, "from": sender(language)}
    if text is not None:
        message["text"] = text
    message.update(extra)
    return {"update_id": next(_update_ids), "message": message}


def callback_update(data: str, language: str = "ru", telegram_id: int = TELEGRAM_ID,
                    username: str | None = None) -> dict:
    """A press of an inline button with ``data`` under a message of the bot."""
    return {"update_id": next(_update_ids), "callback_query": {
        "id": "cbq-1", "from": {**sender(language, telegram_id), "username": username}, "chat_instance": "1",
        "data": data,
        "message": {"message_id": 8, "date": 1, "chat": {"id": telegram_id, "type": "private"}},
    }}


def payment_update(payload: str, amount: int = STARS_PRICE, charge: str = "tg-charge-1", currency: str = "XTR") -> dict:
    return message_update(successful_payment={
        "currency": currency, "total_amount": amount, "invoice_payload": payload,
        "telegram_payment_charge_id": charge, "provider_payment_charge_id": "",
    })


def pre_checkout_update(payload: str, amount: int = STARS_PRICE, language: str = "ru") -> dict:
    return {"update_id": next(_update_ids), "pre_checkout_query": {
        "id": "pcq-1", "from": sender(language), "currency": "XTR", "total_amount": amount, "invoice_payload": payload,
    }}


async def handle(update: dict):
    return await HandleTelegramUpdateUseCase().execute(HandleTelegramUpdateRequest(update=update))


def said(env) -> dict:
    """The keyword arguments of the one message the bot sent."""
    env.bot.send_message.assert_awaited_once()
    return env.bot.send_message.await_args.kwargs


def button(call: dict) -> dict:
    """The first button: the Mini App's."""
    return call["reply_markup"]["inline_keyboard"][0][0]


def rows(call: dict) -> list[dict]:
    """Every button of the message, one per row."""
    return [only for (only,) in call["reply_markup"]["inline_keyboard"]]



def bot_api(answers: dict):
    """A real client whose transport answers by Bot API method name and records the requests."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        sent = json.loads(request.content)
        requests.append((method, sent))
        answer = answers.get(method, (200, {"ok": True, "result": True}))
        status, body = answer(sent) if callable(answer) else answer
        return httpx.Response(status, json=body)

    client = TelegramCustomerBotClient(bot_token=BOT_TOKEN)
    client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, requests


@contextmanager
def setup_environment(answers: dict | None = None, **settings):
    values = {
        "TELEGRAM_CUSTOMER_BOT_TOKEN": BOT_TOKEN, "TELEGRAM_WEBHOOK_SECRET": WEBHOOK_SECRET,
        "TELEGRAM_MINI_APP_URL": MINI_APP_URL, "TELEGRAM_WEBHOOK_URL": "",
        "SUBSCRIPTION_BASE_URL": "https://api.example.test", **settings,
    }
    info = {"url": "https://api.example.test/v1/telegram/webhook", "pending_update_count": 2,
            "allowed_updates": ALLOWED_UPDATES, "has_custom_certificate": False}
    client, requests = bot_api({"getWebhookInfo": (200, {"ok": True, "result": info}), **(answers or {})})
    with ExitStack() as stack:
        for name, value in values.items():
            stack.enter_context(patch.object(Settings, name, value))
        stack.enter_context(patch.object(setup.BaseTelegramBotSetupUseCase, "client", staticmethod(lambda: client)))
        yield requests



BASE = "usecases.api.auth.telegram_auth.base"
USECASE = "usecases.api.auth.telegram_auth.usecase"


def telegram_account(**legal) -> UserAccount:
    return UserAccount.new(
        email=telegram_placeholder_email(TELEGRAM_ID),
        plain_password="x" * 16,
        must_complete_challenge=False,
        telegram_id=TELEGRAM_ID,
        language_code="en",
        is_accepted_tos=legal.get("tos", False),
        is_accepted_privacy_policy=legal.get("privacy", False),
        is_accepted_bandwidth_policy=legal.get("bandwidth", False),
    )


@contextmanager
def telegram_environment(storage: FakeUserStorage, signup_enabled: bool = False):
    """Patch every collaborator of the Telegram account use cases."""
    with ExitStack() as stack:
        base_settings = stack.enter_context(patch(f"{BASE}.Settings"))
        base_settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False
        base_settings.SIGNUP_ENABLED = signup_enabled
        usecase_settings = stack.enter_context(patch(f"{USECASE}.Settings"))
        usecase_settings.TELEGRAM_CUSTOMER_BOT_TOKEN = BOT_TOKEN
        usecase_settings.TELEGRAM_INIT_DATA_MAX_AGE = 3600
        stack.enter_context(patch(f"{BASE}.get_user_storage", return_value=storage))
        stack.enter_context(patch("usecases.storage.shortcuts.get_user_storage", return_value=storage))
        stack.enter_context(patch(f"{BASE}.DMELock", FakeLock.factory()))
        herald = MagicMock()
        herald.send_server_event = AsyncMock()
        stack.enter_context(patch(f"{BASE}.get_herald", return_value=herald))
        stack.enter_context(patch("usecases.api.auth.base.get_session_storage", return_value=AsyncMock()))
        registered = stack.enter_context(
            patch("usecases.api.auth.base.BaseAuthUseCase.account_registered", new=AsyncMock())
        )
        yield SimpleEnvironment(usecase_settings=usecase_settings, registered=registered, herald=herald)


class SimpleEnvironment:
    def __init__(self, **parts):
        self.__dict__.update(parts)



def invoice_client(link: str | None = LINK, error: Exception | None = None) -> MagicMock:
    client = MagicMock()
    client.return_value.create_invoice_link = AsyncMock(return_value=link, side_effect=error)
    client.return_value.close = AsyncMock()
    return client


async def create_invoice(
        env, product_id: str = STARS_PRODUCT.id, client: MagicMock | None = None, token: str = BOT_TOKEN):
    client = client or invoice_client()
    with patch.object(stars_purchase, "TelegramCustomerBotClient", client), \
            patch.object(stars_purchase.Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", token):
        response = await CreateStarsInvoiceUseCase().execute(
            CreateStarsInvoiceRequest(token=access_token(env.accounts.user), product_id=product_id)
        )
    return response, client
