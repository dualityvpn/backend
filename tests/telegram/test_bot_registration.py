"""Registering the customer bot with Telegram: the admin call and the start-up sync."""
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import admin as admin_endpoints
from settings import Settings
from usecases.api.telegram_bot import setup
from usecases.api.telegram_bot.constants import ALLOWED_UPDATES
from usecases.api.telegram_bot.models import ConfigureTelegramBotRequest, GetTelegramBotStatusRequest
from usecases.api.telegram_bot.setup import BotSync, ConfigureTelegramBotUseCase, GetTelegramBotStatusUseCase
from tests.telegram.bot_fakes import bot_api, setup_environment
from tests.telegram.telegram_fakes import BOT_TOKEN, MINI_APP_URL, WEBHOOK_SECRET


class TestRegisteringTheBot:

    @pytest.mark.asyncio
    async def test_setup_registers_the_webhook_and_the_menu_button(self):
        with setup_environment() as requests:
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())

        assert not response.errors, response.errors
        calls = dict(requests)
        assert calls["setWebhook"] == {
            "url": "https://api.example.test/v1/telegram/webhook",
            "secret_token": WEBHOOK_SECRET,
            "allowed_updates": ["message", "pre_checkout_query", "subscription", "callback_query"],
            "drop_pending_updates": False,
        }
        assert calls["setChatMenuButton"] == {
            "menu_button": {"type": "web_app", "text": "Duality VPN", "web_app": {"url": MINI_APP_URL}},
        }
        value = response.value
        assert value.is_registered is True
        assert value.menu_button_set is True
        assert value.webhook_url == value.expected_webhook_url == "https://api.example.test/v1/telegram/webhook"
        assert (value.pending_update_count, value.mini_app_url) == (2, MINI_APP_URL)

    @pytest.mark.asyncio
    async def test_setup_registers_the_command_menu_in_the_bots_languages(self):
        with setup_environment() as requests:
            await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        menus = [body for method, body in requests if method == "setMyCommands"]
        assert [m.get("language_code") for m in menus] == [None, "ru", "es", "pt"]
        assert [c["command"] for c in menus[0]["commands"]] == ["start", "plans", "terms", "support", "paysupport"]
        assert menus[0]["commands"][4]["description"] == "Payment help"
        assert menus[1]["commands"][1]["description"] == "Тарифы и цены"
        assert menus[1]["commands"][2]["description"] == "Условия и правила"
        assert menus[2]["commands"][3]["description"] == "Contactar con soporte"
        assert menus[3]["commands"][4]["description"] == "Ajuda com pagamentos"
        assert all(0 < len(c["description"]) <= 256 for m in menus for c in m["commands"])

    @pytest.mark.asyncio
    async def test_an_explicit_webhook_url_wins(self):
        with setup_environment(TELEGRAM_WEBHOOK_URL="https://hooks.example.test/tg") as requests:
            await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        assert dict(requests)["setWebhook"]["url"] == "https://hooks.example.test/tg"

    @pytest.mark.asyncio
    async def test_queued_updates_are_not_dropped_without_force_they_may_be_payments(self):
        """getWebhookInfo reports 2 pending updates in this environment."""
        with setup_environment() as requests:
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest(drop_pending_updates=True))
        assert response.errors[0].status == 409
        assert "2 updates are queued" in response.errors[0].message
        assert [method for method, _ in requests] == ["getWebhookInfo"], "setWebhook was not called"

    @pytest.mark.asyncio
    async def test_with_force_they_are_dropped(self):
        with setup_environment() as requests:
            await ConfigureTelegramBotUseCase().execute(
                ConfigureTelegramBotRequest(drop_pending_updates=True, force_drop=True)
            )
        assert dict(requests)["setWebhook"]["drop_pending_updates"] is True

    @pytest.mark.asyncio
    async def test_with_nothing_queued_dropping_needs_no_force(self):
        with setup_environment({"getWebhookInfo": (200, {"ok": True, "result": {"url": "", "pending_update_count": 0}})}) \
                as requests:
            await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest(drop_pending_updates=True))
        assert dict(requests)["setWebhook"]["drop_pending_updates"] is True

    @pytest.mark.asyncio
    async def test_without_a_mini_app_url_only_the_webhook_is_set(self):
        with setup_environment(TELEGRAM_MINI_APP_URL="") as requests:
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        assert "setChatMenuButton" not in dict(requests)
        assert response.value.menu_button_set is False

    @pytest.mark.asyncio
    @pytest.mark.parametrize("settings", [
        {"TELEGRAM_WEBHOOK_SECRET": ""},
        {"TELEGRAM_WEBHOOK_SECRET": "has spaces and !"},
        {"TELEGRAM_WEBHOOK_SECRET": "x" * 257},
        {"TELEGRAM_WEBHOOK_URL": "http://plain.example.test/hook"},
    ])
    async def test_nothing_is_sent_to_telegram_with_a_bad_secret_or_url(self, settings):
        with setup_environment(**settings) as requests:
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        assert response.errors[0].status == 503
        assert requests == []

    @pytest.mark.asyncio
    async def test_a_refusal_by_telegram_is_a_502_without_the_token_or_the_secret(self):
        with setup_environment({"setWebhook": (400, {"ok": False, "description": "Bad Request: bad webhook"})}):
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        (error,) = response.errors
        assert error.status == 502
        assert BOT_TOKEN not in str(error)
        assert WEBHOOK_SECRET not in str(error)

    @pytest.mark.asyncio
    async def test_status_reports_what_telegram_has_and_whether_it_matches(self):
        with setup_environment(SUBSCRIPTION_BASE_URL="https://other.example.test") as requests:
            value = (await GetTelegramBotStatusUseCase().execute(GetTelegramBotStatusRequest())).value
        assert [method for method, _ in requests] == ["getWebhookInfo"]
        assert value.is_registered is False
        assert value.expected_webhook_url == "https://other.example.test/v1/telegram/webhook"
        assert value.webhook_url == "https://api.example.test/v1/telegram/webhook"
        assert value.menu_button_set is None

    def test_without_a_bot_token_setup_says_so(self):
        with patch.object(Settings, "TELEGRAM_CUSTOMER_BOT_TOKEN", ""):
            with pytest.raises(Exception) as raised:
                setup.BaseTelegramBotSetupUseCase.client()
        assert raised.value.status == 503

    def test_the_admin_endpoints_need_the_admin_credential(self):
        app = FastAPI()
        app.include_router(admin_endpoints.router_v1)
        client = TestClient(app)
        assert client.get("/v1/admin/telegram/bot").status_code == 401
        assert client.post("/v1/admin/telegram/bot", json={}).status_code == 401
        for route in admin_endpoints.router_v1.routes:
            if "telegram" in route.path:
                assert admin_endpoints.basic_auth in [d.call for d in route.dependant.dependencies]


class TestWebhookSecret:

    def test_setup_refuses_a_secret_shorter_than_32(self):
        from sdk.security.telegram_webhook_secret import is_usable_webhook_secret
        assert is_usable_webhook_secret("a" * 31) is False
        assert is_usable_webhook_secret("a" * 32) is True

    def test_the_webhook_refuses_everything_while_the_configured_secret_is_short(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from application.web.endpoints import telegram as endpoints
        app = FastAPI()
        app.include_router(endpoints.webhook_router_v1)
        short = "s" * 31
        with patch.object(Settings, "TELEGRAM_WEBHOOK_SECRET", short), \
                patch.object(endpoints.HandleTelegramUpdateUseCase, "execute", new=AsyncMock()) as handle:
            response = TestClient(app).post("/v1/telegram/webhook", json={"update_id": 1},
                                            headers={"X-Telegram-Bot-Api-Secret-Token": short})
        assert response.status_code == 401
        handle.assert_not_awaited()


class TestRegistrationAtStartUp:
    """ensure_bot_registered: what differs from this environment is set; nothing else is."""

    @staticmethod
    def matching_answers(**override) -> dict:
        from adapters.notifications.telegram_messages import TelegramNotice, notice_text
        from usecases.api.telegram_bot.setup import expected_commands
        info = {"url": "https://api.example.test/v1/telegram/webhook", "pending_update_count": 0,
                "allowed_updates": ALLOWED_UPDATES}
        answers = {
            "getWebhookInfo": (200, {"ok": True, "result": info}),
            "getChatMenuButton": (200, {"ok": True, "result": {
                "type": "web_app", "text": "Duality VPN", "web_app": {"url": MINI_APP_URL}}}),
            # each language's menu, as setMyCommands set it
            "getMyCommands": lambda sent: (200, {"ok": True, "result": [
                {"command": c, "description": d} for c, d in expected_commands(sent.get("language_code"))]}),
        }
        # each language's profile texts, as set before
        answers["getMyName"] = (200, {"ok": True, "result": {"name": "Duality VPN"}})
        answers["getMyDescription"] = lambda sent: (200, {"ok": True, "result": {
            "description": notice_text(TelegramNotice.BOT_DESCRIPTION, sent.get("language_code"))}})
        answers["getMyShortDescription"] = lambda sent: (200, {"ok": True, "result": {
            "short_description": notice_text(TelegramNotice.BOT_SHORT_DESCRIPTION, sent.get("language_code"))}})
        answers.update(override)
        return answers

    @staticmethod
    async def run(answers: dict, **settings):
        values = {
            "TELEGRAM_CUSTOMER_BOT_TOKEN": BOT_TOKEN, "TELEGRAM_WEBHOOK_SECRET": WEBHOOK_SECRET,
            "TELEGRAM_MINI_APP_URL": MINI_APP_URL, "TELEGRAM_WEBHOOK_URL": "",
            "SUBSCRIPTION_BASE_URL": "https://api.example.test", **settings,
        }
        client, requests = bot_api(answers)
        with ExitStack() as stack:
            for name, value in values.items():
                stack.enter_context(patch.object(Settings, name, value))
            stack.enter_context(patch.object(setup, "TelegramCustomerBotClient", MagicMock(return_value=client)))
            changed = await setup.ensure_bot_registered()
        return changed, [method for method, _ in requests], requests

    @pytest.mark.asyncio
    async def test_when_everything_matches_only_the_webhook_is_set_again_for_the_secret(self):
        changed, methods, requests = await self.run(self.matching_answers())
        assert changed == BotSync(webhook=True)
        assert [m for m in methods if m.startswith("set")] == ["setWebhook"], methods
        assert methods.count("getMyCommands") == 4
        body = dict(requests)["setWebhook"]
        assert body["secret_token"] == WEBHOOK_SECRET
        assert body["drop_pending_updates"] is False

    @pytest.mark.asyncio
    async def test_a_missing_language_menu_is_set_alone(self):
        def commands(sent):
            from usecases.api.telegram_bot.setup import expected_commands
            language = sent.get("language_code")
            menu = [] if language == "pt" else expected_commands(language)
            return 200, {"ok": True, "result": [{"command": c, "description": d} for c, d in menu]}

        changed, methods, requests = await self.run(self.matching_answers(getMyCommands=commands))
        assert changed == BotSync(webhook=True, commands=["pt"])
        assert [body.get("language_code") for method, body in requests if method == "setMyCommands"] == ["pt"]

    @pytest.mark.asyncio
    async def test_a_wrong_allowed_updates_is_fixed_without_dropping_updates(self):
        info = {"url": "https://api.example.test/v1/telegram/webhook", "pending_update_count": 3,
                "allowed_updates": ["message", "pre_checkout_query"]}
        changed, methods, requests = await self.run(self.matching_answers(
            getWebhookInfo=(200, {"ok": True, "result": info})))
        assert changed.webhook is True
        assert "setWebhook" in methods
        body = dict(requests)["setWebhook"]
        assert body["allowed_updates"] == ALLOWED_UPDATES
        assert body["drop_pending_updates"] is False
        assert body["secret_token"] == WEBHOOK_SECRET
        assert "setChatMenuButton" not in methods

    @pytest.mark.asyncio
    async def test_without_a_bot_token_nothing_is_done(self):
        changed, methods, _ = await self.run(self.matching_answers(), TELEGRAM_CUSTOMER_BOT_TOKEN="")
        assert changed == BotSync()
        assert methods == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("settings", [
        {"SUBSCRIPTION_BASE_URL": ""},                              # the URL would fall back to another host
        {"TELEGRAM_WEBHOOK_SECRET": "short"},
        {"SUBSCRIPTION_BASE_URL": "http://api.example.test"},       # not https
    ])
    async def test_an_environment_without_a_webhook_host_or_secret_of_its_own_is_left_alone(self, settings):
        changed, methods, _ = await self.run(self.matching_answers(), **settings)
        assert changed == BotSync()
        assert methods == []

    @pytest.mark.asyncio
    async def test_a_telegram_failure_is_logged_not_raised(self):
        changed, _, _ = await self.run({"getWebhookInfo": (502, {"ok": False, "description": "Bad Gateway"})})
        assert changed == BotSync()


class TestRegistrationLeavesOtherBotsAlone:

    @pytest.mark.asyncio
    async def test_a_webhook_of_another_environment_is_left_alone(self, caplog):
        import logging
        info = {"url": "https://api.staging.example.test/v1/telegram/webhook", "allowed_updates": ["message"]}
        with caplog.at_level(logging.ERROR):
            changed, methods, _ = await TestRegistrationAtStartUp.run(TestRegistrationAtStartUp.matching_answers(
                getWebhookInfo=(200, {"ok": True, "result": info})))
        assert changed == BotSync()
        assert not [m for m in methods if m.startswith("set")], methods
        assert any("TELEGRAM_BOT_OTHER_ENVIRONMENT" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_the_admin_call_still_repoints_it(self):
        info = {"url": "https://api.staging.example.test/v1/telegram/webhook", "pending_update_count": 0}
        with setup_environment({"getWebhookInfo": (200, {"ok": True, "result": info})}) as requests:
            response = await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        assert not response.errors
        assert dict(requests)["setWebhook"]["url"] == "https://api.example.test/v1/telegram/webhook"

    @pytest.mark.asyncio
    async def test_an_unset_webhook_is_set(self):
        changed, methods, _ = await TestRegistrationAtStartUp.run(TestRegistrationAtStartUp.matching_answers(
            getWebhookInfo=(200, {"ok": True, "result": {"url": ""}})))
        assert changed.webhook is True
        assert "setWebhook" in methods

    @pytest.mark.asyncio
    async def test_another_bot_than_this_environment_expects_is_left_alone(self, caplog):
        import logging
        answers = TestRegistrationAtStartUp.matching_answers(
            getMe=(200, {"ok": True, "result": {"id": 1, "is_bot": True, "username": "example_test_bot"}}))
        with caplog.at_level(logging.ERROR):
            changed, methods, _ = await TestRegistrationAtStartUp.run(
                answers, TELEGRAM_CUSTOMER_BOT_USERNAME="@example_vpn_bot")
        assert changed == BotSync()
        assert methods == ["getMe"]
        assert any("TELEGRAM_BOT_OTHER_BOT" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_the_expected_bot_is_registered(self):
        answers = TestRegistrationAtStartUp.matching_answers(
            getMe=(200, {"ok": True, "result": {"id": 1, "is_bot": True, "username": "Example_VPN_Bot"}}))
        changed, methods, _ = await TestRegistrationAtStartUp.run(answers, TELEGRAM_CUSTOMER_BOT_USERNAME="example_vpn_bot")
        assert methods[0] == "getMe"
        assert changed.webhook is True


class TestTheBotsProfile:
    """Name, description and short description in each language: set only where they differ."""

    @pytest.mark.asyncio
    async def test_a_description_that_differs_is_set_in_that_language_only(self):
        from adapters.notifications.telegram_messages import TelegramNotice, notice_text

        def descriptions(sent):
            language = sent.get("language_code")
            text = "old text" if language == "ru" else notice_text(TelegramNotice.BOT_DESCRIPTION, language)
            return 200, {"ok": True, "result": {"description": text}}

        answers = TestRegistrationAtStartUp.matching_answers()
        answers["getMyDescription"] = descriptions
        changed, methods, requests = await TestRegistrationAtStartUp.run(answers)
        assert changed == BotSync(webhook=True, descriptions=["ru"])
        (body,) = [body for method, body in requests if method == "setMyDescription"]
        assert body["language_code"] == "ru"
        assert body["description"].startswith("Duality VPN защищает")

    @pytest.mark.asyncio
    async def test_an_empty_profile_gets_everything_and_the_name_in_every_language(self):
        answers = TestRegistrationAtStartUp.matching_answers()
        for method, field in (("getMyName", "name"), ("getMyDescription", "description"),
                              ("getMyShortDescription", "short_description")):
            answers[method] = (200, {"ok": True, "result": {field: ""}})
        changed, methods, requests = await TestRegistrationAtStartUp.run(answers)
        assert methods.count("setMyDescription") == methods.count("setMyShortDescription") == 4
        (name,) = [body for method, body in requests if method == "setMyName"]
        assert name == {"name": "Duality VPN"}, "one default name, no language"

    @pytest.mark.asyncio
    async def test_the_admin_call_sets_texts_but_compares_the_name(self):
        answers = {"getMyName": (200, {"ok": True, "result": {"name": "Duality VPN"}})}
        with setup_environment(answers) as requests:
            await ConfigureTelegramBotUseCase().execute(ConfigureTelegramBotRequest())
        methods = [method for method, _ in requests]
        assert methods.count("setMyDescription") == 4
        assert methods.count("setMyShortDescription") == 4
        assert "setMyName" not in methods, "Telegram limits how often a name may change"

    def test_the_texts_fit_telegrams_limits(self):
        from adapters.notifications.telegram_messages import _TEXTS, TelegramNotice
        for language in ("en", "es", "pt", "ru"):
            assert 0 < len(_TEXTS[TelegramNotice.BOT_DESCRIPTION][language]) <= 512
            assert 0 < len(_TEXTS[TelegramNotice.BOT_SHORT_DESCRIPTION][language]) <= 120
            assert len(_TEXTS[TelegramNotice.BOT_DESCRIPTION][language].split("\n")) <= 4


    @pytest.mark.asyncio
    async def test_a_refusal_of_one_item_leaves_the_others_to_be_set(self):
        answers = TestRegistrationAtStartUp.matching_answers()
        for method, field in (("getMyDescription", "description"), ("getMyShortDescription", "short_description")):
            answers[method] = (200, {"ok": True, "result": {field: ""}})
        calls = {"n": 0}

        def too_many_once(sent):
            calls["n"] += 1
            return (429, {"ok": False, "description": "Too Many Requests"}) if calls["n"] == 1 else (
                200, {"ok": True, "result": True})

        answers["setMyDescription"] = too_many_once
        changed, methods, _ = await TestRegistrationAtStartUp.run(answers)
        assert methods.count("setMyDescription") == 4
        assert methods.count("setMyShortDescription") == 4
        assert None not in changed.descriptions
        assert "ru" in changed.descriptions
        assert changed.menu_button is False
        assert "setChatMenuButton" not in methods, "the rest of the sync still ran"

    @pytest.mark.asyncio
    async def test_the_name_comes_from_the_setting(self):
        answers = TestRegistrationAtStartUp.matching_answers()
        changed, _, requests = await TestRegistrationAtStartUp.run(answers, PRODUCT_NAME="Duality VPN Staging")
        assert changed.name is True
        assert [body for method, body in requests if method == "setMyName"] == [{"name": "Duality VPN Staging"}]
