"""/plans of the customer bot: the plans sold with the catalogue's payment methods, their prices, and a method that
cannot be paid with yet. Methods, products and prices are read from the catalogue in use."""
from unittest.mock import patch

import pytest
from duality_config.catalog import CatalogEntry, InstalledConfig

from adapters.notifications.telegram_messages import TelegramNotice, notice_text, price_text
from tests.fakes.mongo import IndexedFakeDatabase
from tests.fakes.payment_methods import PAYMENT_URL, FakeProvider, a_method, payments_in_memory
from tests.telegram.bot_fakes import bot_environment, callback_update, handle, message_update, said
from usecases.api.subscription.payment_methods.providers import PaymentProviders


def a_product() -> CatalogEntry:
    """The first product the method sells by the month."""
    return next(p for p in InstalledConfig.catalog().get_external_products(a_method().id) if p.period_months == 1)


def buttons(call: dict) -> list[dict]:
    return [button for row in call["reply_markup"]["inline_keyboard"] for button in row]


@pytest.fixture
def bot():
    """The webhook with no payment provider installed."""
    with bot_environment(None) as env, patch.object(PaymentProviders, "_installed", {}):
        yield env


async def press(env, data: str, language: str = "ru") -> tuple[str, dict]:
    env.bot.send_message.reset_mock()
    response = await handle(callback_update(data, language=language))
    return response.value.handled, said(env)


@pytest.mark.asyncio
class TestPlans:

    async def test_plans_lists_each_product_a_method_sells(self, bot):
        response = await handle(message_update("/plans", language="ru"))

        call = said(bot)
        assert response.value.handled == "plans"
        assert call["text"] == notice_text(TelegramNotice.PLANS_CHOOSE, "ru")
        sold = [p for p in InstalledConfig.catalog().get_external_products(a_method().id) if p.period_months in (1, 12)]
        assert [b["callback_data"] for b in buttons(call)] == [f"plans:{p.config_product_id}" for p in sold]

    async def test_a_product_shows_its_price_with_each_method_and_back(self, bot):
        product = a_product()
        methods = [method for method in InstalledConfig.payment_methods() if product.external_price(method.id)]

        handled, call = await press(bot, f"plans:{product.config_product_id}")

        assert handled == "plans_product"
        *pays, back = buttons(call)
        assert pays == [{"text": notice_text(TelegramNotice.PLANS_PAY_BUTTON, "ru",
                                             price=price_text(product.external_price(method.id).price,
                                                              product.external_price(method.id).currency),
                                             method=method.label("ru")),
                         "callback_data": f"plans:{product.config_product_id}:{method.id}"} for method in methods]
        assert all(pay["text"].startswith("💳 Оплатить ") for pay in pays)
        assert back["callback_data"] == "plans"

    @pytest.mark.parametrize("language", ["en", "es", "pt", "ru"])
    async def test_every_pay_button_carries_the_card_mark_whatever_the_method(self, bot, language):
        for method in InstalledConfig.payment_methods():
            assert notice_text(TelegramNotice.PLANS_PAY_BUTTON, language, price="1", method=method.label(language)
                               ).startswith("💳 ")

    async def test_a_method_without_a_provider_is_temporarily_unavailable_with_support_and_back(self, bot):
        method, product = a_method(), a_product()

        handled, call = await press(bot, f"plans:{product.config_product_id}:{method.id}")

        assert handled == "plans_pay"
        assert call["text"] == notice_text(TelegramNotice.PLANS_METHOD_UNAVAILABLE, "ru", method=method.label("ru"))
        support, back = buttons(call)
        assert support == {"text": notice_text(TelegramNotice.COMMAND_SUPPORT, "ru"), "callback_data": "plans:support"}
        assert back["callback_data"] == f"plans:{product.config_product_id}"

    async def test_support_answers_as_the_support_command(self, bot):
        with patch("settings.Settings.TELEGRAM_SUPPORT_EMAIL", "help@example.test"):
            handled, call = await press(bot, "plans:support")
        assert handled == "support"
        assert call["text"] == notice_text(TelegramNotice.BOT_SUPPORT, "ru", email="help@example.test")

    async def test_back_from_a_product_lists_the_plans_again(self, bot):
        handled, call = await press(bot, "plans")
        assert handled == "plans"
        assert call["text"] == notice_text(TelegramNotice.PLANS_CHOOSE, "ru")

    async def test_a_method_with_a_provider_links_the_payment(self, bot):
        method, product = a_method(), a_product()
        provider = FakeProvider()
        with patch.object(PaymentProviders, "_installed", {method.id: provider}), \
                payments_in_memory(IndexedFakeDatabase()):
            handled, call = await press(bot, f"plans:{product.config_product_id}:{method.id}", language="en")

        assert handled == "plans_pay"
        link, back = buttons(call)
        assert link["url"] == PAYMENT_URL and link["text"].startswith("💳 ")
        order, = provider.orders
        assert (order.buyer.account_id, order.product.config_product_id) == (bot.user.uuid,
                                                                             product.config_product_id)

    async def test_without_methods_the_bot_says_there_are_no_plans_here(self, bot):
        with patch.object(InstalledConfig, "payment_methods", return_value=()):
            await handle(message_update("/plans", language="en"))
        call = said(bot)
        assert call["text"] == notice_text(TelegramNotice.PLANS_EMPTY, "en")
        assert call.get("reply_markup") is None

    async def test_an_unknown_product_lists_the_plans(self, bot):
        handled, call = await press(bot, "plans:no_such_product")
        assert handled == "plans_product"
        assert call["text"] == notice_text(TelegramNotice.PLANS_CHOOSE, "ru")


def test_a_price_is_written_with_its_sign_and_whole_amounts_without_decimals():
    assert price_text(100.0, "RUB") == "100 ₽"
    assert price_text(4.5, "EUR") == "4.50 €"
    assert price_text(10, "XYZ") == "10 XYZ"
