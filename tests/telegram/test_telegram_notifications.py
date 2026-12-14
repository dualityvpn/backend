"""
Messages to customers through the customer bot, and the notice a Telegram
account gets when the traffic limit suspends it.
"""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest


from tests.telegram.telegram_fakes import BOT_TOKEN, TELEGRAM_ID, telegram_user
from adapters.notifications.telegram_adapter import (
    TelegramDeliveryError, TelegramMessage, TelegramNotificationsAdapter, TelegramRecipientUnavailable,
)
from adapters.notifications.telegram_messages import (
    TelegramNotice, _TEXTS, local_date, notice_language, notice_text,
)
from tests.fakes.accounts import Accounts
from interfaces.user.traffic import UserTrafficInterface
from tasks.notifications import send_telegram
from tasks.notifications.send_telegram import SendTelegramEvent, SendTelegramEventObserver

MESSAGE = TelegramMessage(account=uuid4(), chat_id=TELEGRAM_ID, text="привет")


def adapter_answering(status: int = 200, error: Exception | None = None):
    """An adapter whose HTTP client is replaced by a recorder."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if error:
            raise error
        return httpx.Response(status, json={"ok": status == 200})

    adapter = TelegramNotificationsAdapter(bot_token=BOT_TOKEN)
    adapter._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return adapter, requests


class TestAdapter:

    @pytest.mark.asyncio
    async def test_send_calls_send_message_of_the_customer_bot(self):
        import json
        adapter, requests = adapter_answering(200)
        await adapter.send(MESSAGE)
        (request,) = requests
        assert str(request.url) == f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        body = json.loads(request.content)
        assert body["chat_id"] == TELEGRAM_ID
        assert body["text"] == "привет"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [403, 400])
    async def test_a_user_who_cannot_be_written_to_is_not_an_error_to_retry(self, status):
        adapter, _ = adapter_answering(status)
        with pytest.raises(TelegramRecipientUnavailable):
            await adapter.send(MESSAGE)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [429, 500, 502])
    async def test_other_refusals_can_be_retried(self, status):
        adapter, _ = adapter_answering(status)
        with pytest.raises(TelegramDeliveryError):
            await adapter.send(MESSAGE)

    @pytest.mark.asyncio
    async def test_a_network_error_never_carries_the_bot_token(self):
        adapter, _ = adapter_answering(error=httpx.ConnectError(f"cannot reach /bot{BOT_TOKEN}/sendMessage"))
        with pytest.raises(TelegramDeliveryError) as raised:
            await adapter.send(MESSAGE)
        assert BOT_TOKEN not in str(raised.value)
        assert raised.value.__cause__ is None
        assert raised.value.__suppress_context__

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [200, 403, 500])
    async def test_the_http_clients_own_request_log_does_not_carry_the_bot_token(self, status, caplog):
        """httpx logs every request URL at INFO; a Bot API URL contains the token."""
        adapter, _ = adapter_answering(status)
        with caplog.at_level("DEBUG"):
            try:
                await adapter.send(MESSAGE)
            except Exception:  # noqa
                pass
        assert "sendMessage" in caplog.text, "the request was logged by httpx (otherwise this test proves nothing)"
        assert BOT_TOKEN not in caplog.text
        assert "/bot***/sendMessage" in caplog.text

    def test_redaction_keeps_other_records_as_they_are(self):
        import logging
        from sdk.security.telegram_log_redaction import BotTokenRedactionFilter, redact_bot_token
        record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "HTTP Request: %s %s", ("GET", "https://x/y"), None)
        assert BotTokenRedactionFilter().filter(record) is True
        assert record.getMessage() == "HTTP Request: GET https://x/y"
        assert record.args == ("GET", "https://x/y")
        assert redact_bot_token("https://api.telegram.org/bot1:Ab-_9/getMe") == "https://api.telegram.org/bot***/getMe"

    @pytest.mark.asyncio
    async def test_nothing_is_sent_without_a_token(self):
        with pytest.raises(TelegramDeliveryError):
            await TelegramNotificationsAdapter(bot_token="").send(MESSAGE)


class TestTexts:

    @pytest.mark.parametrize("code,language", [
        ("ru", "ru"), ("ru-RU", "ru"), ("RU", "ru"), ("en", "en"), ("es", "es"), ("es-MX", "es"), ("pt", "pt"),
        ("pt-br", "pt"), ("de", "en"), ("uk", "en"), (None, "en"), ("", "en"),
    ])
    def test_the_mini_apps_four_languages_english_for_everyone_else(self, code, language):
        assert notice_language(code) == language

    def test_every_notice_exists_in_all_four_languages_with_the_same_placeholders(self):
        import string
        assert set(_TEXTS) == set(TelegramNotice)
        for notice, texts in _TEXTS.items():
            assert set(texts) == {"en", "es", "pt", "ru"}, notice
            assert all(texts.values()), notice
            fields = {lang: {f for _, f, _, _ in string.Formatter().parse(text) if f} for lang, text in texts.items()}
            assert len({frozenset(f) for f in fields.values()}) == 1, (notice, fields)

    def test_the_suspension_notice_names_the_date_traffic_comes_back(self):
        until = datetime(2026, 11, 2, 9, 30, tzinfo=timezone.utc)
        def text(language):
            return notice_text(TelegramNotice.TRAFFIC_SUSPENDED_UNTIL, language, until=local_date(until, language))
        assert "2 ноября" in text("ru")
        assert "2 November" in text("en")
        assert "возобновится" in text("ru")

    def test_the_suspension_notice_without_a_date(self):
        assert "{" not in notice_text(TelegramNotice.TRAFFIC_SUSPENDED, "ru")


class TestQueue:

    @pytest.mark.asyncio
    async def test_a_message_is_queued_for_the_worker(self):
        scheduler = AsyncMock()
        with patch.object(send_telegram, "get_scheduler", new=AsyncMock(return_value=scheduler)), \
                patch.object(send_telegram.Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", BOT_TOKEN):
            assert await SendTelegramEvent.raise_background(MESSAGE) is True
        name, payload = scheduler.enqueue_job.await_args.args
        assert name == "SendTelegramEvent.raise_event"
        assert payload["chat_id"] == TELEGRAM_ID
        assert payload["text"] == "привет"

    @pytest.mark.asyncio
    async def test_nothing_is_queued_while_the_bot_is_not_configured(self):
        scheduler = AsyncMock()
        with patch.object(send_telegram, "get_scheduler", new=AsyncMock(return_value=scheduler)), \
                patch.object(send_telegram.Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", ""):
            assert await SendTelegramEvent.raise_background(MESSAGE) is False
        scheduler.enqueue_job.assert_not_awaited()

    def test_the_worker_knows_the_job(self):
        from application.background.bootstrap import WorkerSettings
        from tasks.base.register import register_event_observers  # noqa: F401
        names = {getattr(f, "__qualname__", getattr(f, "name", "")) for f in WorkerSettings.functions}
        assert "SendTelegramEvent.raise_event" in names

    @pytest.mark.asyncio
    async def test_the_worker_sends_with_the_customer_bot_token(self):
        with patch.object(send_telegram, "TelegramNotificationsAdapter") as adapter_cls, \
                patch.object(send_telegram.Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", BOT_TOKEN):
            adapter_cls.return_value.send = AsyncMock()
            adapter_cls.return_value.close = AsyncMock()
            await SendTelegramEventObserver().handle_event(SendTelegramEvent(data=MESSAGE))
        adapter_cls.assert_called_once_with(bot_token=BOT_TOKEN)
        adapter_cls.return_value.send.assert_awaited_once_with(MESSAGE)
        adapter_cls.return_value.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_user_who_blocked_the_bot_does_not_fail_the_job(self):
        with patch.object(send_telegram, "TelegramNotificationsAdapter") as adapter_cls:
            adapter_cls.return_value.send = AsyncMock(side_effect=TelegramRecipientUnavailable("status=403"))
            adapter_cls.return_value.close = AsyncMock()
            await SendTelegramEventObserver().handle_event(SendTelegramEvent(data=MESSAGE))

    @pytest.mark.asyncio
    async def test_a_failed_delivery_is_retried_a_few_times_then_dropped(self):
        from arq import Retry
        manager = MagicMock()
        manager.raise_event = AsyncMock(side_effect=TelegramDeliveryError("status=500"))
        payload = MESSAGE.model_dump(mode="json")
        with patch.object(send_telegram, "get_manager", return_value=manager):
            with pytest.raises(Retry):
                await SendTelegramEvent.raise_event({"job_try": 1}, payload)
            await SendTelegramEvent.raise_event({"job_try": send_telegram.MAX_ATTEMPTS}, payload)


class TestTrafficSuspensionNotice:
    """UserTrafficInterface.suspend, the existing traffic-limit suspension."""

    @staticmethod
    def interface(user, queued) -> UserTrafficInterface:
        with patch("interfaces.user.base.cache_storage", return_value=AsyncMock()), \
                patch("interfaces.user.base.get_herald", return_value=MagicMock(send_server_event=AsyncMock())):
            interface = UserTrafficInterface(user_id=user.uuid)
        interface._user_account = user
        interface.current_package = AsyncMock(return_value=MagicMock(should_fallback=lambda: False))
        interface.next_reset = AsyncMock(return_value=datetime(2026, 11, 2, 9, 30, tzinfo=timezone.utc))
        interface.set_next_reset = AsyncMock()
        interface.notify_user = AsyncMock()
        return interface

    @staticmethod
    async def suspend(interface, queued):
        ban = MagicMock()
        ban.return_value.execute = AsyncMock(return_value=MagicMock(value=MagicMock(success=True)))
        with patch("interfaces.user.traffic.BanUserUseCase", ban), \
                patch("tasks.notifications.send_telegram.SendTelegramEvent.raise_background", new=queued):
            await interface.suspend(check_fallback=True)
        return ban

    @pytest.mark.asyncio
    async def test_a_telegram_account_is_told_when_the_traffic_limit_suspends_it(self):
        user, queued = telegram_user(), AsyncMock(return_value=True)
        interface = self.interface(user, queued)
        ban = await self.suspend(interface, queued)

        ban.return_value.execute.assert_awaited_once()
        (message,) = queued.await_args.args
        assert message.chat_id == TELEGRAM_ID
        assert message.account == user.uuid
        assert "трафик" in message.text
        assert "возобновится 2 ноября." in message.text
        assert "09:30" not in message.text

    @pytest.mark.asyncio
    async def test_an_english_speaking_account_gets_english(self):
        user, queued = telegram_user(), AsyncMock(return_value=True)
        user.language_code = "en"
        await self.suspend(self.interface(user, queued), queued)
        assert "traffic" in queued.await_args.args[0].text

    @pytest.mark.asyncio
    async def test_an_account_without_a_telegram_identity_gets_no_message(self):
        user, queued = Accounts.with_tier(), AsyncMock(return_value=True)
        await self.suspend(self.interface(user, queued), queued)
        queued.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_failing_notice_never_raises_into_the_suspension(self):
        user, queued = telegram_user(), AsyncMock(side_effect=RuntimeError("redis down"))
        interface = self.interface(user, queued)
        ban = await self.suspend(interface, queued)   # must not raise

        ban.return_value.execute.assert_awaited_once()
        interface.notify_user.assert_awaited_once()
        interface.herald.send_server_event.assert_awaited()

    @pytest.mark.asyncio
    async def test_an_unknown_account_never_raises_either(self):
        user, queued = telegram_user(), AsyncMock(return_value=True)
        interface = self.interface(user, queued)
        interface._user_account = None
        interface.lazy_user_account = AsyncMock(side_effect=RuntimeError("Unable to find user account"))
        assert await interface.notify_telegram_suspended(until=None) is False


class TestTheSuspensionNoticeInEveryLanguage:

    @pytest.mark.parametrize("language,date", [
        ("en", "17 October"), ("es", "17 de octubre"), ("pt", "17 de outubro"), ("ru", "17 октября"),
        ("de", "17 October"), (None, "17 October"),
    ])
    def test_the_date_is_the_day_in_the_users_language_without_the_time(self, language, date):
        from adapters.notifications.telegram_messages import local_date
        assert local_date(datetime(2026, 10, 17, 23, 30, tzinfo=timezone.utc), language) == date

    def test_the_day_is_taken_in_utc(self):
        from datetime import timedelta
        from adapters.notifications.telegram_messages import local_date
        moscow = timezone(timedelta(hours=3))
        assert local_date(datetime(2026, 10, 18, 1, 30, tzinfo=moscow), "en") == "17 October"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language,words,date", [
        ("en", "traffic", "2 November"), ("es", "tráfico", "2 de noviembre"),
        ("pt", "tráfego", "2 de novembro"), ("ru", "трафик", "2 ноября"),
    ])
    async def test_both_variants_carry_the_mini_app_and_website_buttons(self, language, words, date):
        from usecases.api.telegram_bot import notices
        user, queued = telegram_user(), AsyncMock(return_value=True)
        user.language_code = language
        interface = TestTrafficSuspensionNotice.interface(user, queued)
        with patch.object(notices.Settings, "TELEGRAM_MINI_APP_URL", "https://app.example.test/tg"), \
                patch.object(notices.Settings, "TELEGRAM_SITE_URL", "https://example.com"), \
                patch("tasks.notifications.send_telegram.SendTelegramEvent.raise_background", new=queued):
            for until in (datetime(2026, 11, 2, 9, 30, tzinfo=timezone.utc), None):
                await interface.notify_telegram_suspended(until=until)
        dated, undated = (call.args[0] for call in queued.await_args_list)
        assert words in dated.text
        assert date in dated.text
        assert words in undated.text
        assert date not in undated.text
        for message in (dated, undated):
            open_button, website = (row[0] for row in message.reply_markup["inline_keyboard"])
            assert open_button["web_app"] == {"url": "https://app.example.test/tg"}
            assert website["url"] == f"https://example.com/{language}"


# The emoji a text may carry: the mark of a way to pay.
PAYMENT_MARKS = frozenset({"⭐", "💳"})


class TestTheStyle:
    """
    Plain, factual texts: no exclamation marks, em-dashes or emoji (only the marks of a way to pay: ⭐ Stars, 💳 a payment
    method outside them); markup only in chat messages.
    """

    @staticmethod
    def all_texts():
        for notice, texts in _TEXTS.items():
            for language, text in texts.items():
                yield notice, language, text

    def test_no_exclamation_mark_em_dash_or_emoji(self):
        import unicodedata
        for notice, language, text in self.all_texts():
            assert "!" not in text and "—" not in text, (notice, language)
            emoji = [c for c in text if unicodedata.category(c) == "So" and c not in PAYMENT_MARKS]
            assert not emoji, (notice, language, emoji)

    def test_no_hype(self):
        for notice, language, text in self.all_texts():
            lowered = text.lower()
            for word in ("welcome aboard", "seamless", "blazing", "unlock", "thrilled", "here's", "simply", "just "):
                assert word not in lowered, (notice, language, word)

    def test_markup_is_only_bold_and_links_and_only_in_chat_messages(self):
        import re
        from adapters.notifications.telegram_messages import HTML_NOTICES
        for notice, language, text in self.all_texts():
            tags = re.findall(r"<[^>]*>", text)
            if notice in HTML_NOTICES:
                assert all(re.fullmatch(r'</?b>|<a href="\{\w+\}">|</a>', tag) for tag in tags), (notice, language)
            else:
                assert not tags and "&" not in text, (notice, language)

    def test_start_is_at_most_four_lines(self):
        for language, text in _TEXTS[TelegramNotice.BOT_WELCOME].items():
            assert len(text.split("\n")) <= 4, language

    def test_values_in_chat_messages_cannot_add_markup(self):
        text = notice_text(TelegramNotice.BOT_SUPPORT, "en", email="<b>x</b>&y")
        assert "&lt;b&gt;x&lt;/b&gt;&amp;y" in text
        assert notice_text(TelegramNotice.PURCHASE_STARS_CANCELLED, "en", until="1 & 2", days="3").count("&amp;") == 0
