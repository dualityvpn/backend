"""What each kind of Telegram update does to the customer bot, and what Telegram is answered."""
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_text
from adapters.telegram.customer_bot import TelegramDeliveryError
from model.account.account import ProfileTier
from model.payments.telegram_stars import StarsPaymentStatus
from sdk.usecase import ApplicationError
from usecases.api.subscription.telegram_stars.payload import InvoicePayload
from usecases.api.telegram_bot import webhook
from usecases.api.telegram_bot.webhook import HandleTelegramUpdateUseCase
from tests.telegram.bot_fakes import (
    bot_environment, button, handle, message_update, payment_update, pre_checkout_update, rows, said,
)
from tests.fakes.catalog import STARS_PRODUCT
from tests.telegram.telegram_fakes import (
    DAY, MINI_APP_URL, now, STARS_PRICE, TELEGRAM_ID, telegram_user, with_subscription,
)


class TestStart:

    @pytest.mark.asyncio
    async def test_start_creates_the_account_and_greets_with_the_mini_app_button(self):
        with bot_environment(None) as env:
            response = await handle(message_update("/start"))

            assert response.value.handled == "start"
            user = env.user
            assert user.telegram_id == TELEGRAM_ID
            assert user.language_code == "ru"
            assert user.tier.tier == ProfileTier.FREE
            assert user.signup_source is None
            assert user.legal_info.is_accepted_tos is False, "the bot accepts no policy for the user"
            call = said(env)
            assert call["chat_id"] == TELEGRAM_ID
            assert call["text"].startswith("<b>Duality VPN</b>\nОткройте приложение")
            assert rows(call) == [
                {"text": "Открыть Duality VPN", "web_app": {"url": MINI_APP_URL}},
                {"text": "Наш сайт", "url": "https://example.com/ru"},
                *DOCUMENT_ROWS["ru"],
            ]
            env.bot.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_the_start_parameter_is_recorded_as_the_source(self):
        with bot_environment(None) as env:
            await handle(message_update("/start channel_news_17"))
            assert env.user.signup_source == "channel_news_17"

    @pytest.mark.asyncio
    async def test_a_later_start_with_another_tag_does_not_replace_the_source(self):
        with bot_environment(None) as env:
            await handle(message_update("/start first"))
            env.bot.send_message.reset_mock()
            await handle(message_update("/start second"))
            assert env.user.signup_source == "first"
            said(env)

    @pytest.mark.asyncio
    async def test_a_malformed_start_parameter_is_ignored(self):
        with bot_environment(None) as env:
            await handle(message_update("/start not a tag!"))
            assert env.user.telegram_id == TELEGRAM_ID
            assert env.user.signup_source is None

    @pytest.mark.asyncio
    async def test_start_addressed_to_the_bot_by_name_and_english(self):
        with bot_environment(None) as env:
            assert (await handle(message_update("/start@ExampleVpnBot tag_1", language="en"))).value.handled == "start"
            assert env.user.signup_source == "tag_1"
            call = said(env)
            assert call["text"].startswith("<b>Duality VPN</b>\nOpen the app")
            assert button(call)["text"] == "Open Duality VPN"

    @pytest.mark.asyncio
    async def test_start_for_an_existing_account_changes_nothing_but_greets(self):
        existing = with_subscription(telegram_user(), now() + DAY)
        with bot_environment(existing) as env:
            await handle(message_update("/start"))
            assert env.user.uuid == existing.uuid
            assert env.user.tier.is_premium
            said(env)

    @pytest.mark.asyncio
    async def test_without_a_mini_app_url_only_the_website_link_is_offered(self):
        with bot_environment(None, mini_app_url="") as env:
            await handle(message_update("/start"))
            assert rows(said(env)) == [{"text": "Наш сайт", "url": "https://example.com/ru"}, *DOCUMENT_ROWS["ru"]]

    @pytest.mark.asyncio
    async def test_a_plain_message_has_the_mini_app_button_only(self):
        with bot_environment(None, mini_app_url="") as env:
            await handle(message_update("hello"))
            assert said(env)["reply_markup"] is None

    @pytest.mark.asyncio
    async def test_a_greeting_that_cannot_be_delivered_is_still_a_handled_update(self):
        with bot_environment(None) as env:
            env.bot.send_message.side_effect = TelegramDeliveryError("status=403")
            response = await handle(message_update("/start"))
            assert not response.errors
            assert response.value.handled == "start"
            assert env.user.telegram_id == TELEGRAM_ID

    @pytest.mark.asyncio
    async def test_an_account_that_cannot_be_created_now_does_not_fail_the_update(self):
        with bot_environment(None) as env:
            env.accounts.create = AsyncMock(side_effect=RuntimeError("mongo down"))
            response = await handle(message_update("/start"))
            assert not response.errors
            assert response.value.handled == "start"
            said(env)


class TestOtherMessages:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("text", ["hello", "/help", "/startx", "start", None])
    async def test_anything_else_gets_the_same_button_and_creates_nothing(self, text):
        with bot_environment(None) as env:
            response = await handle(message_update(text))
            assert response.value.handled == "message"
            assert env.accounts.doc is None
            call = said(env)
            assert "приложении" in call["text"]
            assert button(call)["web_app"] == {"url": MINI_APP_URL}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("update", [
        message_update("/start", chat_type="group"),
        message_update("/start", chat_type="supergroup"),
        {"update_id": 1, "message": {"chat": {"id": 1, "type": "private"}, "text": "/start"}},
        {"update_id": 2, "message": {"chat": {"id": 1, "type": "private"}, "text": "/start",
                                     "from": {"id": 9, "is_bot": True}}},
        {"update_id": 3, "edited_message": {"chat": {"id": 1}, "text": "/start"}},
        {"update_id": 4, "callback_query": {"id": "1"}},
        {"update_id": 5, "my_chat_member": {}},
        {"update_id": 6},
        {"no": "update_id"},
        {},
    ])
    async def test_everything_the_bot_does_not_handle_is_accepted_and_ignored(self, update):
        with bot_environment(None) as env:
            response = await handle(update)
            assert not response.errors
            assert response.value.handled == "ignored"
            env.bot.send_message.assert_not_awaited()
            assert env.accounts.doc is None


class TestPreCheckout:

    @pytest.mark.asyncio
    async def test_an_allowed_purchase_is_confirmed(self):
        with bot_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            response = await handle(pre_checkout_update(payload))

            assert response.value.handled == "pre_checkout_ok"
            call = env.bot.answer_pre_checkout_query.await_args
            assert call.args == ("pcq-1",)
            assert call.kwargs["ok"] is True
            assert call.kwargs["error_message"] is None
            assert env.payments.all() == [], "nothing is recorded before the money moves"

    @pytest.mark.asyncio
    async def test_a_store_subscriber_is_refused_with_the_localized_reason(self):
        user = telegram_user(tier=ProfileTier.SUBSCRIPTION, active_until=now() + DAY, access_level_id="basic")
        with bot_environment(user) as env:
            response = await handle(pre_checkout_update(str(InvoicePayload(STARS_PRODUCT.id, user.uuid))))
            assert response.value.handled == "pre_checkout_refused"
            call = env.bot.answer_pre_checkout_query.await_args.kwargs
            assert call["ok"] is False
            assert "подписка" in call["error_message"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("payload,amount", [
        ("garbage", STARS_PRICE),
        ("OTHER", STARS_PRICE),
        ("OWN", 1),
    ])
    async def test_a_wrong_payload_or_amount_is_refused(self, payload, amount):
        with bot_environment(telegram_user()) as env:
            payload = {"OWN": str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid)),
                       "OTHER": str(InvoicePayload(STARS_PRODUCT.id, uuid4()))}.get(payload, payload)
            await handle(pre_checkout_update(payload, amount=amount))
            call = env.bot.answer_pre_checkout_query.await_args.kwargs
            assert call["ok"] is False
            assert call["error_message"]

    @pytest.mark.asyncio
    async def test_a_decision_that_takes_too_long_is_a_refusal_inside_telegrams_limit(self):
        async def slow(self, request):
            await asyncio.sleep(5)

        with bot_environment(telegram_user()) as env, \
                patch.object(webhook, "PRECHECK_DECISION_TIMEOUT", 0.05), \
                patch.object(webhook.PrecheckStarsPaymentUseCase, "execute", new=slow):
            started = asyncio.get_event_loop().time()
            response = await handle(pre_checkout_update(f"dv1:{STARS_PRODUCT.id}:" + "a" * 32, language="en"))
            assert asyncio.get_event_loop().time() - started < 1
            assert response.value.handled == "pre_checkout_refused"
            call = env.bot.answer_pre_checkout_query.await_args.kwargs
            assert call["ok"] is False
            assert "not available" in call["error_message"]

    def test_the_two_waits_fit_in_telegrams_ten_seconds(self):
        assert webhook.PRECHECK_DECISION_TIMEOUT + webhook.PRECHECK_ANSWER_TIMEOUT < 10

    @pytest.mark.asyncio
    async def test_an_answer_telegram_did_not_take_is_still_a_handled_update(self):
        with bot_environment(telegram_user()) as env:
            env.bot.answer_pre_checkout_query.side_effect = TelegramDeliveryError("timeout")
            response = await handle(pre_checkout_update(str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))))
            assert not response.errors


class TestSuccessfulPayment:

    @pytest.mark.asyncio
    async def test_a_paid_charge_is_granted_and_confirmed(self):
        with bot_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            response = await handle(payment_update(payload, charge="tg-777"))

            assert response.value.handled == "payment_granted"
            (payment,) = env.payments.all()
            assert payment.telegram_payment_charge_id == "tg-777"
            assert payment.status == StarsPaymentStatus.APPLIED
            assert (payment.amount_stars, payment.currency, payment.invoice_payload) == (STARS_PRICE, "XTR", payload)
            assert env.adapty.calls[0]["store_transaction_id"] == "tg-777"
            call = said(env)
            assert "Оплата получена" in call["text"]
            assert local_date(payment.access_until, "ru") in call["text"]
            assert button(call)["web_app"] == {"url": MINI_APP_URL}

    @pytest.mark.asyncio
    async def test_the_same_update_delivered_again_does_nothing(self):
        with bot_environment(telegram_user()) as env:
            update = payment_update(str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid)))
            await handle(update)
            again = await handle(update)

            assert again.value.handled == "duplicate"
            assert not again.errors
            assert len(env.adapty.calls) == 1
            env.bot.send_message.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_the_same_charge_in_a_new_update_is_not_granted_twice(self):
        """Telegram's update id changed (or the bookkeeping was lost): the grant's own idempotency holds."""
        with bot_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            await handle(payment_update(payload, charge="c1"))
            await handle(payment_update(payload, charge="c1"))
            assert len(env.adapty.calls) == 1
            assert len(env.payments.all()) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", ["amount", "foreign"])
    async def test_a_charge_that_can_never_be_delivered_is_returned_and_the_payer_told(self, case):
        with bot_environment(telegram_user()) as env:
            own = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            update = {
                "amount": payment_update(own, amount=1, charge="tg-wrong"),
                "foreign": payment_update(str(InvoicePayload(STARS_PRODUCT.id, uuid4())), charge="tg-wrong"),
            }[case]
            response = await handle(update)

            assert not response.errors
            assert response.value.handled == "payment_refunded"
            (payment,) = env.payments.all()
            assert payment.status == StarsPaymentStatus.REFUNDED
            assert payment.reject_reason
            assert env.adapty.calls == []
            env.telegram.return_value.refund_star_payment.assert_awaited_once_with(TELEGRAM_ID, "tg-wrong")
            told = env.queued.await_args.args[0]
            assert told.text == notice_text(TelegramNotice.BOT_PAYMENT_REFUNDED, "ru")
            env.bot.send_message.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", ["garbage", "currency"])
    async def test_a_charge_that_will_never_apply_is_final_recorded_reported_and_not_retried(self, case):
        with bot_environment(telegram_user()) as env:
            own = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            update = {
                "garbage": payment_update("garbage"),
                "currency": payment_update(own, currency="USD"),
            }[case]
            response = await handle(update)

            assert not response.errors, "Telegram is answered 200: a repeat could not change the outcome"
            assert response.value.handled == "payment_not_granted"
            (payment,) = env.payments.all()
            assert payment.status == StarsPaymentStatus.REJECTED
            assert payment.reject_reason
            assert env.adapty.calls == []
            assert "PAID BUT NOT GRANTED" in env.herald.send_server_event.await_args_list[0].args[0]
            assert "не удалось активировать" in said(env)["text"]
            assert (await handle(update)).value.handled == "duplicate"

    @pytest.mark.asyncio
    async def test_a_recorded_charge_that_cannot_be_applied_now_is_answered_200_and_swept_later(self):
        """Once the charge is on file, Telegram is not asked to deliver it again."""
        with bot_environment(telegram_user()) as env:
            update = payment_update(str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid)), charge="tg-later")
            env.adapty.fail = ApplicationError(status=503, message="down", error_source="adapty")

            response = await handle(update)
            assert not response.errors
            assert response.value.handled == "payment_pending"
            (payment,) = env.payments.all()
            assert payment.status == StarsPaymentStatus.PENDING
            assert "в течение нескольких минут" in said(env)["text"]
            assert (await handle(update)).value.handled == "duplicate"

            # the sweep, a few minutes later
            from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
            env.adapty.fail = None
            swept = await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=5))
            assert swept == {"applied": 1}
            assert env.payments.all()[0].status == StarsPaymentStatus.APPLIED
            assert len(env.adapty.calls) == 1
            told = env.queued.await_args.args[0]
            assert told.chat_id == TELEGRAM_ID
            assert "Оплата получена" in told.text

    @pytest.mark.asyncio
    async def test_only_a_charge_that_could_not_be_recorded_is_delivered_again(self):
        with bot_environment(telegram_user()) as env:
            update = payment_update(str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid)), charge="tg-x")
            env.payments.update = AsyncMock(side_effect=ConnectionError("mongo down"))
            failed = await handle(update)
            assert failed.errors
            assert failed.errors[0].status == 503
            env.bot.send_message.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_payer_without_an_account_gets_one_and_a_foreign_invoice_is_still_refused(self):
        with bot_environment(None) as env:
            response = await handle(payment_update(str(InvoicePayload(STARS_PRODUCT.id, uuid4()))))
            assert response.value.handled == "payment_refunded"
            assert env.user.telegram_id == TELEGRAM_ID
            assert env.payments.all()[0].reject_reason == "payload_mismatch"


class TestUpdateBookkeeping:

    @pytest.mark.asyncio
    async def test_an_update_being_handled_by_another_request_is_not_handled_twice(self):
        with bot_environment(None) as env:
            update = message_update("/start")
            env.redis.data[f"telegram:update:{update['update_id']}"] = webhook.IN_PROGRESS
            response = await handle(update)
            assert response.errors[0].status == 503
            env.bot.send_message.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_without_redis_updates_are_still_handled(self):
        with bot_environment(telegram_user()) as env:
            env.redis.broken = True
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            assert (await handle(payment_update(payload))).value.handled == "payment_granted"

    @pytest.mark.asyncio
    async def test_a_bug_in_a_handler_is_accepted_not_repeated(self):
        with bot_environment(None) as env, \
                patch.object(HandleTelegramUpdateUseCase, "start", new=AsyncMock(side_effect=KeyError("bug"))):
            update = message_update("/start")
            response = await handle(update)
            assert not response.errors
            assert response.value.handled == "failed"
            assert (await handle(update)).value.handled == "duplicate"
            env.bot.close.assert_awaited()


class TestRefusedGrantsAreFinal:
    """Answers of the (reviewed) grant below 500 never make Telegram deliver the update again."""

    @pytest.mark.asyncio
    async def test_a_payer_whose_account_cannot_be_ensured_now_is_recorded_pending_not_rejected(self):
        """A transient failure to ensure the account is not a final no_account."""
        with bot_environment(None) as env, \
                patch.object(HandleTelegramUpdateUseCase, "ensure_account", new=AsyncMock()):
            update = payment_update(str(InvoicePayload(STARS_PRODUCT.id, uuid4())), charge="tg-orphan")
            response = await handle(update)

            assert not response.errors
            assert response.value.handled == "payment_pending"
            (payment,) = env.payments.all()
            assert payment.status == StarsPaymentStatus.PENDING
            assert payment.user_id is None
            assert (await handle(update)).value.handled == "duplicate"

    @pytest.mark.asyncio
    async def test_a_known_charge_in_a_new_update_with_other_data_is_final_and_changes_nothing(self):
        with bot_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            await handle(payment_update(payload, charge="c1"))
            response = await handle(payment_update(payload, amount=1, charge="c1"))
            assert not response.errors
            assert response.value.handled == "payment_not_granted"
            assert len(env.adapty.calls) == 1
            assert env.payments.all()[0].status == StarsPaymentStatus.APPLIED

    @pytest.mark.asyncio
    async def test_the_payload_is_stored_with_the_charge(self):
        with bot_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            await handle(payment_update(payload, charge="c1"))
            assert env.payments.all()[0].invoice_payload == payload


class TestCommandsTelegramPaymentsAskFor:
    """/terms, /support and /paysupport, which Telegram's rules for Stars payments require, in the bot's languages."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language,locale", [("en", "en"), ("ru", "ru"), ("es", "es"), ("pt-br", "pt"),
                                                 ("de", "en"), (None, "en")])
    async def test_terms_links_the_sites_legal_pages_for_the_users_locale(self, language, locale):
        with bot_environment(telegram_user()) as env:
            response = await handle(message_update("/terms", language=language))
            assert response.value.handled == "terms"
            text = said(env)["text"]
        for page in ("tos", "privacy", "bandwidth"):
            assert f"https://example.com/{locale}/legal/{page}" in text
        assert ("Условия" in text) is (locale == "ru")
        assert ("Términos" in text) is (locale == "es")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("command", ["/terms", "/support", "/paysupport"])
    @pytest.mark.parametrize("language,note", [
        ("en", "Telegram support cannot help with purchases made in this bot"),
        ("es", "El soporte de Telegram no puede ayudar con las compras hechas en este bot"),
        ("pt", "O suporte do Telegram não pode ajudar com compras feitas neste bot"),
        ("ru", "Поддержка Telegram не может помочь с покупками в этом боте"),
    ])
    async def test_every_reply_says_telegram_support_cannot_help_and_gives_our_address(self, command, language, note):
        with bot_environment(telegram_user()) as env:
            await handle(message_update(command, language=language))
            text = said(env)["text"]
        assert note in text
        assert str(webhook.Settings.TELEGRAM_SUPPORT_EMAIL) in text

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language,words", [("en", "<b>Support</b>"), ("ru", "<b>Поддержка</b>"),
                                                ("es", "<b>Soporte</b>"), ("pt", "<b>Suporte</b>")])
    async def test_support_gives_the_address_and_the_mini_app_button(self, language, words):
        with bot_environment(telegram_user()) as env:
            assert (await handle(message_update("/support", language=language))).value.handled == "support"
            call = said(env)
        assert words in call["text"]
        assert str(webhook.Settings.TELEGRAM_SUPPORT_EMAIL) in call["text"]
        assert button(call)["web_app"] == {"url": MINI_APP_URL}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language,words", [
        ("en", ["<b>Payment help</b>", "Telegram Stars payment", "Telegram username", "payment date", "in Stars"]),
        ("ru", ["<b>Помощь с оплатой</b>", "оплатой в Telegram Stars", "username в Telegram", "дату оплаты",
                "возвращаются в Stars"]),
        ("es", ["<b>Ayuda con pagos</b>", "pago en Telegram Stars", "usuario de Telegram", "fecha del pago",
                "en Stars"]),
        ("pt", ["<b>Ajuda com pagamentos</b>", "pagamento em Telegram Stars", "usuário do Telegram",
                "data do pagamento", "em Stars"]),
    ])
    async def test_paysupport_says_how_to_get_help_with_a_payment_or_a_refund(self, language, words):
        with bot_environment(telegram_user()) as env:
            assert (await handle(message_update("/paysupport", language=language))).value.handled == "paysupport"
            text = said(env)["text"]
        assert str(webhook.Settings.TELEGRAM_SUPPORT_EMAIL) in text and all(word in text for word in words)

    @pytest.mark.asyncio
    async def test_the_address_comes_from_the_settings(self):
        with bot_environment(telegram_user()) as env, \
                patch.object(webhook.Settings, "TELEGRAM_SUPPORT_EMAIL", "help@example.test"):
            await handle(message_update("/support@ExampleVpnBot"))
            assert "help@example.test" in said(env)["text"]

    @pytest.mark.asyncio
    async def test_commands_create_no_account(self):
        with bot_environment(None) as env:
            for command in ("/terms", "/support", "/paysupport"):
                await handle(message_update(command))
            assert env.accounts.doc is None


WEBSITE_BUTTONS = {
    "en": ("Our website", "https://example.com/en"),
    "es": ("Nuestro sitio web", "https://example.com/es"),
    "pt": ("Nosso site", "https://example.com/pt"),
    "ru": ("Наш сайт", "https://example.com/ru"),
}
DOCUMENT_ROWS = {
    language: [{"text": tos, "url": f"https://example.com/{language}/legal/tos"},
               {"text": privacy, "url": f"https://example.com/{language}/legal/privacy"}]
    for language, (tos, privacy) in {
        "en": ("Terms of Service", "Privacy Policy"),
        "es": ("Términos del servicio", "Política de privacidad"),
        "pt": ("Termos de Serviço", "Política de Privacidade"),
        "ru": ("Условия использования", "Политика конфиденциальности"),
    }.items()
}
OPEN_BUTTONS = {"en": "Open Duality VPN", "es": "Abrir Duality VPN", "pt": "Abrir Duality VPN",
                "ru": "Открыть Duality VPN"}


class TestTheWebsiteButton:
    """"Our website": a plain link to the site's home page in bot chat messages, after the Mini App button."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language", ["en", "es", "pt", "ru"])
    @pytest.mark.parametrize("command", ["/start", "/paysupport"])
    async def test_start_and_paysupport_offer_it_second_in_the_users_language(self, command, language):
        text, url = WEBSITE_BUTTONS[language]
        with bot_environment(None) as env:
            await handle(message_update(command, language=language))
            documents = DOCUMENT_ROWS[language] if command == "/start" else []
            assert rows(said(env)) == [
                {"text": OPEN_BUTTONS[language], "web_app": {"url": MINI_APP_URL}},
                {"text": text, "url": url},
                *documents,
            ]

    @pytest.mark.asyncio
    async def test_another_language_gets_the_english_page(self):
        with bot_environment(None) as env:
            await handle(message_update("/start", language="de"))
            assert rows(said(env))[1] == {"text": "Our website", "url": "https://example.com/en"}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("command", ["/terms", "/support", "hello"])
    async def test_other_replies_do_not_carry_it(self, command):
        with bot_environment(None) as env:
            await handle(message_update(command))
            assert len(rows(said(env))) == 1

    @pytest.mark.asyncio
    async def test_start_links_the_terms_and_the_privacy_policy_last(self):
        """Payment providers' moderation checks that the bot shows its documents."""
        with bot_environment(None) as env:
            await handle(message_update("/start", language="de"))
            assert rows(said(env))[2:] == DOCUMENT_ROWS["en"]

    @pytest.mark.asyncio
    async def test_the_documents_link_the_pages_the_terms_command_shows(self):
        with bot_environment(None) as env:
            await handle(message_update("/start"))
            links = [button["url"] for button in rows(said(env))[2:]]
            await handle(message_update("/terms"))
            terms: str = env.bot.send_message.await_args.kwargs["text"]
            assert links and all(f'href="{link}"' in terms for link in links)

    def test_the_payment_notices_and_the_mini_app_never_carry_it(self):
        from usecases.api.telegram_bot.notices import chat_keyboard
        with patch.object(webhook.Settings, "TELEGRAM_MINI_APP_URL", MINI_APP_URL):
            assert [b for (b,) in chat_keyboard("ru", website=False)["inline_keyboard"]] == [
                {"text": "Открыть Duality VPN", "web_app": {"url": MINI_APP_URL}}]
