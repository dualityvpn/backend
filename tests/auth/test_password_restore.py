"""POST /v1/auth/restore: the password changes only once the reset is confirmed from the link
sent to the account's email.

Before, the request itself replaced the password, so anyone who knew an address could keep its
account's password invalid.
"""
import asyncio
import logging
import re
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


from tests.redis_server import needs_redis, redis_url  # noqa: F401
from tests.telegram.telegram_fakes import TELEGRAM_ID
from tests.fakes.accounts import Accounts, FakeAccountStore
from tests.fakes.redis import ExpiringRedis
from application.web.prepare import get_application
from application.web.endpoints import auth as auth_endpoints
from application.web.site import router as site_router
from model.account.account import telegram_placeholder_email
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.auth.restore import usecase as restore_module
from usecases.api.auth.restore.models import PendingPasswordReset
from usecases.api.auth.restore.request import ConfirmPasswordResetRequest, RestorePasswordRequest
from usecases.api.auth.restore.usecase import ConfirmPasswordResetUseCase, RestorePasswordUseCase

EMAIL = Accounts.EMAIL
PASSWORD = Accounts.PASSWORD
CONFIRMATION_LINK = re.compile(r"https://[^/\"]+/password/confirm/([\w-]+)")
NEW_PASSWORD = re.compile(r"<code[^>]*>\s*([\w-]+)\s*</code>")


@contextmanager
def account(store: FakeAccountStore, cache, known: bool = True):
    """The account's store and Redis; ``known`` is whether the typed address finds the account."""
    with patch("usecases.api.profile.base.get_user_storage", return_value=store), \
            patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
            patch.object(BaseAuthUseCase, "find_user_by_email",
                         new=AsyncMock(side_effect=lambda _: store.user if known else None)), \
            patch.object(restore_module, "cache_storage", return_value=cache), \
            patch.object(restore_module, "SendPushEvent") as push, \
            patch.object(restore_module, "SendEmailEvent") as mail:
        push.raise_background = AsyncMock()
        mail.raise_background = AsyncMock()
        yield mail


def sent_emails(mail) -> list:
    return [call.args[0] for call in mail.raise_background.await_args_list]


def confirmation_token_of(email) -> str:
    return CONFIRMATION_LINK.search(email.html.raw).group(1)


async def ask_reset(store: FakeAccountStore, cache, known: bool = True):
    with account(store, cache, known) as mail:
        response = await RestorePasswordUseCase().execute(RestorePasswordRequest(email=f"  {EMAIL} \n"))
    return response, sent_emails(mail)


async def confirm_reset(store: FakeAccountStore, cache, confirmation_token: str):
    with account(store, cache) as mail:
        response = await ConfirmPasswordResetUseCase().execute(
            ConfirmPasswordResetRequest(confirmation_token=confirmation_token)
        )
    return response, sent_emails(mail)


async def let_the_throttle_pass(cache: ExpiringRedis) -> None:
    await cache.delete(f"passwordReset::{EMAIL}")


@pytest.mark.asyncio
class TestAskPasswordReset:

    async def test_the_address_gets_a_link_and_the_password_stays(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        response, emails = await ask_reset(store, cache)

        assert not response.has_errors()
        assert store.user.is_valid_password(PASSWORD)
        [email] = emails
        assert [recipient.email for recipient in email.recipients] == [EMAIL]
        assert confirmation_token_of(email)
        assert "{{" not in email.html.raw
        assert NEW_PASSWORD.search(email.html.raw) is None

    async def test_the_link_works_for_thirty_minutes(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        _, [email] = await ask_reset(store, cache)

        token = confirmation_token_of(email)
        assert cache.expiries[PendingPasswordReset.cache_key(token)] == timedelta(minutes=30)
        assert cache.expiries[PendingPasswordReset.account_key(store.user.uuid)] == timedelta(minutes=30)

    async def test_an_unknown_address_gets_the_same_answer_and_no_mail(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        response, emails = await ask_reset(store, cache, known=False)

        assert not response.has_errors()
        assert emails == []
        assert cache.data == {}

    async def test_a_telegram_placeholder_address_gets_no_mail(self):
        store, cache = FakeAccountStore(Accounts.registered(telegram_placeholder_email(TELEGRAM_ID))), ExpiringRedis()

        response, emails = await ask_reset(store, cache)

        assert not response.has_errors()
        assert emails == []
        assert cache.data == {}

    async def test_a_second_request_within_the_throttle_sends_nothing(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [first] = await ask_reset(store, cache)

        response, emails = await ask_reset(store, cache)

        assert not response.has_errors()
        assert emails == []
        assert PendingPasswordReset.cache_key(confirmation_token_of(first)) in cache.data

    async def test_a_new_request_stops_the_previous_link(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [first] = await ask_reset(store, cache)
        await let_the_throttle_pass(cache)

        _, [second] = await ask_reset(store, cache)

        response, emails = await confirm_reset(store, cache, confirmation_token_of(first))
        assert response.get_error().status == 400
        assert emails == []
        assert store.user.is_valid_password(PASSWORD)
        response, _ = await confirm_reset(store, cache, confirmation_token_of(second))
        assert not response.has_errors()


@pytest.mark.asyncio
class TestConfirmPasswordReset:

    async def test_the_new_password_is_set_and_mailed(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await ask_reset(store, cache)

        response, emails = await confirm_reset(store, cache, confirmation_token_of(approval))

        assert not response.has_errors()
        [email] = emails
        assert [recipient.email for recipient in email.recipients] == [EMAIL]
        new_password = NEW_PASSWORD.search(email.html.raw).group(1)
        assert store.user.is_valid_password(new_password)
        assert not store.user.is_valid_password(PASSWORD)

    async def test_only_the_password_is_written(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await ask_reset(store, cache)
        store.doc["language_code"] = "de"  # written by another request after the link was sent

        await confirm_reset(store, cache, confirmation_token_of(approval))

        assert store.user.language_code == "de"

    async def test_the_link_works_once(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await ask_reset(store, cache)
        token = confirmation_token_of(approval)
        await confirm_reset(store, cache, token)
        password_hash = store.user.vapid_password

        response, emails = await confirm_reset(store, cache, token)

        error = response.get_error()
        assert error.status == 400
        assert error.message == "Invalid or expired confirmation link"
        assert emails == []
        assert store.user.vapid_password == password_hash

    async def test_an_expired_link_is_a_400(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await ask_reset(store, cache)
        cache.expire_all()

        response, emails = await confirm_reset(store, cache, confirmation_token_of(approval))

        assert response.get_error().status == 400
        assert emails == []
        assert store.user.is_valid_password(PASSWORD)

    async def test_a_made_up_token_is_a_400(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        response, emails = await confirm_reset(store, cache, "made-up")

        assert response.get_error().status == 400
        assert emails == []

    async def test_a_link_sent_to_the_previous_address_is_a_400(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await ask_reset(store, cache)
        store.doc["email"] = "moved@example.com"

        response, emails = await confirm_reset(store, cache, confirmation_token_of(approval))

        assert response.get_error().status == 400
        assert emails == []
        assert store.user.is_valid_password(PASSWORD)


class TestConfirmPasswordResetAgainstRealRedis:
    """The read and delete of a token in one transaction (skipped where no redis-server binary exists)."""

    @needs_redis
    @pytest.mark.asyncio
    async def test_two_confirmations_reset_the_password_once(self, redis_url):  # noqa: F811
        from redis.asyncio import Redis
        redis = Redis.from_url(redis_url)
        store = FakeAccountStore(Accounts.registered())
        _, [approval] = await ask_reset(store, redis)
        confirmation_token = confirmation_token_of(approval)

        with account(store, redis) as mail:
            responses = await asyncio.gather(*[
                ConfirmPasswordResetUseCase().execute(
                    ConfirmPasswordResetRequest(confirmation_token=confirmation_token)
                )
                for _ in range(10)
            ])

        assert [response.has_errors() for response in responses].count(False) == 1
        assert len(sent_emails(mail)) == 1
        await redis.close()


class TestPasswordResetThroughTheApplication:

    @pytest.fixture
    def client(self) -> TestClient:
        # The routers are registered at start-up, which needs the databases; only these are added here.
        with patch("application.setup.logging.__setup_logging__"):
            app = get_application()
        app.include_router(auth_endpoints.router_v1)
        app.include_router(site_router.router_v1)
        return TestClient(app, raise_server_exceptions=False)

    def test_the_password_changes_from_the_button_of_the_link(self, client):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        with account(store, cache) as mail:
            response = client.post("/v1/auth/restore", json={"email": EMAIL})
            assert response.status_code == 200
            assert store.user.is_valid_password(PASSWORD)

            [approval] = sent_emails(mail)
            link = f"/password/confirm/{confirmation_token_of(approval)}"
            page = client.get(link)
            assert page.status_code == 200
            assert '<form method="post"' in page.text
            assert store.user.is_valid_password(PASSWORD)

            page = client.post(link)
            [_, new_password_mail] = sent_emails(mail)

        assert page.status_code == 200
        assert "Your new DualityVPN password is on its way to your email." in page.text
        assert store.user.is_valid_password(NEW_PASSWORD.search(new_password_mail.html.raw).group(1))

    def test_a_used_link_shows_the_not_found_page(self, client):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        with account(store, cache) as mail:
            client.post("/v1/auth/restore", json={"email": EMAIL})
            [approval] = sent_emails(mail)
            link = f"/password/confirm/{confirmation_token_of(approval)}"
            client.post(link)
            password_hash = store.user.vapid_password

            page = client.post(link)

        assert page.status_code == 404
        assert "Page not found" in page.text
        assert store.user.vapid_password == password_hash

    def test_the_access_log_does_not_get_the_token(self, client, caplog):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        with account(store, cache) as mail, caplog.at_level(logging.INFO, logger="uvicorn.access"):
            client.post("/v1/auth/restore", json={"email": EMAIL})
            [approval] = sent_emails(mail)
            confirmation_token = confirmation_token_of(approval)
            client.get(f"/password/confirm/{confirmation_token}")
            client.post(f"/password/confirm/{confirmation_token}")

        assert '"GET /password/confirm/*** HTTP' in caplog.text
        assert '"POST /password/confirm/*** HTTP' in caplog.text
        assert confirmation_token not in caplog.text
