"""Secrets in URLs and in the webhook secret header are kept out of Sentry events."""
from unittest.mock import patch


from application.setup.sentry_scrub import MASK, scrub, scrub_breadcrumb, scrub_event, scrub_text
from settings import Settings

import pytest

BOT_TOKEN = "123456789:AAEexampleexampleexampleexample12345"
SECRET = "w" * 40


class TestUrlSecretsAreRewritten:
    SUB = "https://t.example.com/v1/sub/AbC_def-0123456789AbC_def-0123456789abcdefg?format=json"
    BOT = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    def test_both_url_patterns_are_rewritten(self):
        assert scrub_text(self.SUB) == "https://t.example.com/v1/sub/***?format=json"
        assert scrub_text(self.BOT) == "https://api.telegram.org/bot***/sendMessage"
        assert scrub_text("POST /v1/profile/subscription/rotate") == "POST /v1/profile/subscription/rotate"

    def test_an_error_event_of_a_subscription_request(self):
        event = {
            "request": {"url": self.SUB, "method": "GET", "headers": {"Referer": self.SUB}},
            "transaction": "/v1/sub/AbC_def-0123456789AbC_def-0123456789abcdefg",
            "exception": {"values": [{"value": f"boom for {self.SUB}", "stacktrace": {"frames": [
                {"vars": {"token": "kept-by-name-scrubber", "url": self.SUB}},
            ]}}]},
            "breadcrumbs": {"values": [{"category": "httplib", "data": {"url": self.BOT}}]},
            "extra": {self.SUB: 1, "tuple": (self.BOT, 1)},
        }
        cleaned = scrub_event(event, {})
        text = repr(cleaned)
        assert "AbC_def" not in text and BOT_TOKEN not in text
        assert cleaned["request"]["url"].endswith("/v1/sub/***?format=json")
        assert cleaned["transaction"] == "/v1/sub/***"

    def test_a_transaction_with_an_httpx_span_of_a_bot_api_call(self):
        """What the worker's httpx integration records for sendMessage."""
        transaction = {"type": "transaction", "spans": [
            {"op": "http.client", "description": f"POST {self.BOT}", "data": {"url": self.BOT, "http.query": ""}},
        ]}
        cleaned = scrub_event(transaction, {})
        assert BOT_TOKEN not in repr(cleaned)
        assert cleaned["spans"][0]["description"] == "POST https://api.telegram.org/bot***/sendMessage"

    def test_a_breadcrumb(self):
        crumb = {"type": "http", "category": "httplib", "data": {"url": self.BOT, "method": "POST"}}
        assert scrub_breadcrumb(crumb, {})["data"]["url"] == "https://api.telegram.org/bot***/sendMessage"
        assert scrub_breadcrumb(None, {}) is None and scrub_event(None, {}) is None

    def test_other_values_and_types_are_left_alone(self):
        value = {"n": 1, "f": 1.5, "none": None, "list": [1, "x"], "url": "https://example.com/v1/subscribe"}
        assert scrub(dict(value)) == value

    def test_before_send_scrubs_the_event(self):
        from application.setup import logging as setup_logging
        event = setup_logging._before_send({"logger": "app", "request": {"url": self.SUB}}, {})
        assert "AbC_def" not in repr(event)


class TestWebhookSecretIsMasked:

    def test_the_header_is_masked_in_an_error_event_of_the_webhook_request(self):
        event = {"request": {"url": "https://api.example.test/v1/telegram/webhook", "headers": {
            "X-Telegram-Bot-Api-Secret-Token": SECRET, "Content-Type": "application/json",
        }}}
        with patch.object(Settings, "TELEGRAM_WEBHOOK_SECRET", SECRET):
            cleaned = scrub_event(event, {})
        assert cleaned["request"]["headers"]["X-Telegram-Bot-Api-Secret-Token"] == MASK
        assert cleaned["request"]["headers"]["Content-Type"] == "application/json"
        assert SECRET not in repr(cleaned)

    @pytest.mark.parametrize("name", ["x-telegram-bot-api-secret-token", "X_TELEGRAM_BOT_API_SECRET_TOKEN"])
    def test_any_spelling_of_the_header_and_header_pairs(self, name):
        event = {"request": {"headers": {name: "anything"}},
                 "spans": [{"data": {"http.request.headers": [[name, "anything"], ["accept", "*/*"]]}}]}
        cleaned = scrub_event(event, {})
        assert cleaned["request"]["headers"][name] == MASK
        assert cleaned["spans"][0]["data"]["http.request.headers"] == [[name, MASK], ["accept", "*/*"]]

    def test_the_secret_value_is_masked_wherever_it_appears(self):
        transaction = {"type": "transaction", "extra": {"note": f"compared {SECRET} to x"},
                       "breadcrumbs": {"values": [{"message": f"header={SECRET}"}]}}
        with patch.object(Settings, "TELEGRAM_WEBHOOK_SECRET", SECRET):
            cleaned = scrub_event(transaction, {})
        assert SECRET not in repr(cleaned) and MASK in cleaned["extra"]["note"]


