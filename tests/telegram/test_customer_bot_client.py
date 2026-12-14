"""The Bot API client of the customer bot."""
import asyncio

import pytest

from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from usecases.api.telegram_bot.constants import ALLOWED_UPDATES
from tests.telegram.bot_fakes import bot_api
from tests.telegram.telegram_fakes import BOT_TOKEN, MINI_APP_URL, WEBHOOK_SECRET


class TestBotApiCalls:

    @pytest.mark.asyncio
    async def test_send_message_with_a_button(self):
        client, requests = bot_api({})
        markup = {"inline_keyboard": [[{"text": "Open", "web_app": {"url": MINI_APP_URL}}]]}
        await client.send_message(chat_id=5, text="hi", reply_markup=markup)
        assert requests == [("sendMessage", {
            "chat_id": 5, "text": "hi", "parse_mode": "HTML", "disable_web_page_preview": True,
            "reply_markup": markup,
        })]

    @pytest.mark.asyncio
    async def test_answer_pre_checkout_query(self):
        client, requests = bot_api({})
        await client.answer_pre_checkout_query("q1", ok=True)
        await client.answer_pre_checkout_query("q2", ok=False, error_message="no")
        assert requests == [
            ("answerPreCheckoutQuery", {"pre_checkout_query_id": "q1", "ok": True}),
            ("answerPreCheckoutQuery", {"pre_checkout_query_id": "q2", "ok": False, "error_message": "no"}),
        ]

    @pytest.mark.asyncio
    async def test_a_call_that_takes_too_long_is_given_up(self):
        client = TelegramCustomerBotClient(bot_token=BOT_TOKEN)

        async def never(method, payload):
            await asyncio.sleep(5)

        client.call = never
        with pytest.raises(TelegramDeliveryError, match="timeout"):
            await client.send_message(chat_id=5, text="hi", timeout=0.05)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["send_message", "answer_pre_checkout_query", "set_webhook"])
    async def test_no_refusal_and_no_log_line_carries_the_token_or_the_secret(self, method, caplog):
        name = {"send_message": "sendMessage", "answer_pre_checkout_query": "answerPreCheckoutQuery",
                "set_webhook": "setWebhook"}[method]
        client, _ = bot_api({name: (401, {"ok": False, "description": "Unauthorized"})})
        call = {
            "send_message": lambda: client.send_message(chat_id=5, text="hi"),
            "answer_pre_checkout_query": lambda: client.answer_pre_checkout_query("q", ok=True),
            "set_webhook": lambda: client.set_webhook("https://x.test/h", WEBHOOK_SECRET, ALLOWED_UPDATES),
        }[method]
        with caplog.at_level("DEBUG"), pytest.raises(TelegramDeliveryError) as raised:
            await call()
        assert raised.value.status == 401
        for secret in (BOT_TOKEN, WEBHOOK_SECRET):
            assert secret not in str(raised.value)
            assert secret not in caplog.text
