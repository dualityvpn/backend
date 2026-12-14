"""PATCH /v1/profile/settings/email: the new address is stored only once the change is approved
from the link sent to the current address (through the bot for an account with a placeholder address).

Before, any session changed the account's email at once, and a password reset to the new
address then took the account over.
"""
import asyncio
import logging
import re
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError


from tests.redis_server import needs_redis, redis_url  # noqa: F401
from tests.telegram.telegram_fakes import TELEGRAM_ID
from tests.fakes.accounts import Accounts, FakeAccountStore
from tests.fakes.redis import ExpiringRedis
from application.web.prepare import get_application
from application.web.endpoints import profile as profile_endpoints
from application.web.site import router as site_router
from model.account import UserAccount
from model.account.account import telegram_placeholder_email
from sdk.security.model import Token
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.profile.edit.email import usecase as email_module
from usecases.api.profile.edit.email.request import ChangeEmailRequest, ConfirmEmailChangeRequest
from usecases.api.profile.edit.email.usecase import ChangeEmailUseCase, ConfirmEmailChangeUseCase

OLD_EMAIL = Accounts.EMAIL
NEW_EMAIL = "new.owner@example.com"
TYPED_NEW_EMAIL = "  New.Owner@Example.COM \n"
CONFIRMATION_LINK = re.compile(r"https://[^/\"]+/email/confirm/([\w-]+)")


def make_telegram_user() -> UserAccount:
    user = Accounts.registered(telegram_placeholder_email(TELEGRAM_ID))
    user.telegram_id = TELEGRAM_ID
    return user


def access_token(user: UserAccount) -> Token:
    return Token(exp=0, jwt_string="x", scopes=[], user_id=user.uuid)


@contextmanager
def account(store: FakeAccountStore, cache, taken_by: UserAccount | None = None):
    """The account's store and Redis; ``taken_by`` is the other active account found by the new email."""
    with patch("usecases.api.profile.base.get_user_storage", return_value=store), \
            patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
            patch.object(BaseAuthUseCase, "find_user_by_email", new=AsyncMock(return_value=taken_by)), \
            patch.object(email_module, "cache_storage", return_value=cache), \
            patch.object(email_module, "ask_email_change_approval", new=AsyncMock(return_value=True)), \
            patch.object(email_module, "SendEmailEvent") as mail:
        mail.raise_background = AsyncMock()
        yield mail


def sent_emails(mail) -> list:
    return [call.args[0] for call in mail.raise_background.await_args_list]


def confirmation_token_of(email) -> str:
    return CONFIRMATION_LINK.search(email.html.raw).group(1)


async def request_change(store: FakeAccountStore, cache, taken_by: UserAccount | None = None):
    with account(store, cache, taken_by) as mail:
        response = await ChangeEmailUseCase().execute(
            ChangeEmailRequest(token=access_token(store.user), email=TYPED_NEW_EMAIL)
        )
    return response, sent_emails(mail)


async def confirm_change(store: FakeAccountStore, cache, confirmation_token: str, taken_by: UserAccount | None = None):
    with account(store, cache, taken_by) as mail:
        response = await ConfirmEmailChangeUseCase().execute(
            ConfirmEmailChangeRequest(confirmation_token=confirmation_token)
        )
    return response, sent_emails(mail)


class TestChangeEmailRequest:

    def test_email_is_trimmed_and_lowercased(self):
        request = ChangeEmailRequest(token=access_token(Accounts.registered()), email=TYPED_NEW_EMAIL)
        assert request.email == NEW_EMAIL

    def test_invalid_email_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            ChangeEmailRequest(token=access_token(Accounts.registered()), email="not-an-email")


@pytest.mark.asyncio
class TestRequestEmailChange:

    async def test_the_current_address_is_asked_to_approve(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        response, emails = await request_change(store, cache)

        assert not response.has_errors()
        assert response.value.pending is True
        assert store.user.email == OLD_EMAIL
        assert set(cache.expiries.values()) == {timedelta(hours=24)}
        [email] = emails
        assert [recipient.email for recipient in email.recipients] == [OLD_EMAIL]
        assert NEW_EMAIL in email.html.raw
        assert confirmation_token_of(email)
        assert "{{" not in email.html.raw

    async def test_a_telegram_account_is_asked_through_the_bot(self):
        user = make_telegram_user()
        store, cache = FakeAccountStore(user), ExpiringRedis()

        with account(store, cache) as mail:
            response = await ChangeEmailUseCase().execute(
                ChangeEmailRequest(token=access_token(user), email=TYPED_NEW_EMAIL)
            )
            telegram = email_module.ask_email_change_approval

        assert response.value.pending is True
        assert sent_emails(mail) == []
        telegram.assert_awaited_once()
        assert telegram.await_args.args[0].telegram_id == TELEGRAM_ID
        assert telegram.await_args.args[1] == NEW_EMAIL
        assert CONFIRMATION_LINK.fullmatch(telegram.await_args.kwargs["approval_link"])

    async def test_the_bot_message_carries_the_new_email_and_the_link(self):
        from usecases.api.telegram_bot import notices
        link = "https://api.example.test/email/confirm/token"
        with patch.object(notices, "queue", new=AsyncMock(return_value=True)) as queue:
            await notices.ask_email_change_approval(make_telegram_user(), NEW_EMAIL, approval_link=link)

        account_id, chat_id, text, keyboard = queue.await_args.args
        assert chat_id == TELEGRAM_ID
        assert f"<b>{NEW_EMAIL}</b>" in text
        assert keyboard["inline_keyboard"][0][0]["url"] == link

    async def test_an_account_with_no_email_or_telegram_is_a_400(self):
        store, cache = FakeAccountStore(Accounts.registered(telegram_placeholder_email(TELEGRAM_ID))), ExpiringRedis()

        response, emails = await request_change(store, cache)

        error = response.get_error()
        assert error.status == 400
        assert error.message == "The account has no email or Telegram to approve the change"
        assert cache.data == {}
        assert emails == []

    async def test_email_of_another_active_account_is_a_409(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()

        response, emails = await request_change(store, cache, taken_by=Accounts.registered(NEW_EMAIL))

        error = response.get_error()
        assert error.status == 409
        assert error.message == "Another active account uses this email"
        assert cache.data == {}
        assert emails == []

    async def test_the_current_email_is_a_400(self):
        store, cache = FakeAccountStore(Accounts.registered(NEW_EMAIL)), ExpiringRedis()

        response, emails = await request_change(store, cache)

        error = response.get_error()
        assert error.status == 400
        assert error.message == "Same email provided"
        assert emails == []

    async def test_a_new_request_replaces_the_pending_change(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [first] = await request_change(store, cache)
        _, [second] = await request_change(store, cache)

        response, _ = await confirm_change(store, cache, confirmation_token_of(first))
        assert response.get_error().status == 400
        assert store.user.email == OLD_EMAIL

        response, _ = await confirm_change(store, cache, confirmation_token_of(second))
        assert not response.has_errors()
        assert store.user.email == NEW_EMAIL


@pytest.mark.asyncio
class TestConfirmEmailChange:

    async def test_a_valid_token_changes_the_email(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)

        response, _ = await confirm_change(store, cache, confirmation_token_of(approval))

        assert not response.has_errors()
        assert store.user.email == NEW_EMAIL

    async def test_the_new_address_is_told_of_the_change(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)

        _, [notice] = await confirm_change(store, cache, confirmation_token_of(approval))

        assert [recipient.email for recipient in notice.recipients] == [NEW_EMAIL]
        assert NEW_EMAIL in notice.html.raw
        assert "https://dualityvpn.io/support" in notice.html.raw
        assert "{{" not in notice.html.raw

    async def test_a_token_is_used_once(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)
        await confirm_change(store, cache, confirmation_token_of(approval))

        response, emails = await confirm_change(store, cache, confirmation_token_of(approval))

        assert response.get_error().status == 400
        assert emails == []

    async def test_an_expired_token_is_rejected(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)
        cache.expire_all()

        response, emails = await confirm_change(store, cache, confirmation_token_of(approval))

        error = response.get_error()
        assert error.status == 400
        assert error.message == "Invalid or expired confirmation link"
        assert store.user.email == OLD_EMAIL
        assert emails == []

    async def test_an_invalid_token_is_rejected(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        await request_change(store, cache)

        response, emails = await confirm_change(store, cache, "not-a-token")

        assert response.get_error().status == 400
        assert store.user.email == OLD_EMAIL
        assert emails == []

    async def test_a_token_of_an_email_changed_since_is_rejected(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)
        store.doc["email"] = "other@example.com"

        response, emails = await confirm_change(store, cache, confirmation_token_of(approval))

        assert response.get_error().status == 400
        assert store.user.email == "other@example.com"
        assert emails == []

    async def test_an_email_taken_meanwhile_is_a_409(self):
        store, cache = FakeAccountStore(Accounts.registered()), ExpiringRedis()
        _, [approval] = await request_change(store, cache)

        response, emails = await confirm_change(
            store, cache, confirmation_token_of(approval), taken_by=Accounts.registered(NEW_EMAIL)
        )

        assert response.get_error().status == 409
        assert store.user.email == OLD_EMAIL
        assert emails == []


class TestConfirmEmailChangeAgainstRealRedis:
    """The read and delete of a token in one transaction (skipped where no redis-server binary exists)."""

    @needs_redis
    @pytest.mark.asyncio
    async def test_two_confirmations_apply_the_change_once(self, redis_url):  # noqa: F811
        from redis.asyncio import Redis
        redis = Redis.from_url(redis_url)
        store = FakeAccountStore(Accounts.registered())
        _, [approval] = await request_change(store, redis)
        confirmation_token = confirmation_token_of(approval)

        with account(store, redis) as mail:
            responses = await asyncio.gather(*[
                ConfirmEmailChangeUseCase().execute(ConfirmEmailChangeRequest(confirmation_token=confirmation_token))
                for _ in range(10)
            ])

        assert [response.has_errors() for response in responses].count(False) == 1
        assert len(sent_emails(mail)) == 1
        assert store.user.email == NEW_EMAIL
        await redis.close()


class TestChangeEmailThroughTheApplication:

    @pytest.fixture
    def client(self) -> TestClient:
        # The routers are registered at start-up, which needs the databases; only these are added here.
        with patch("application.setup.logging.__setup_logging__"):
            app = get_application()
        app.include_router(profile_endpoints.router_v1)
        app.include_router(site_router.router_v1)
        return TestClient(app, raise_server_exceptions=False)

    @staticmethod
    def bearer(user: UserAccount) -> dict:
        token: str = BaseAuthUseCase.create_access_token(user.uuid, scopes=BaseAuthUseCase().user_granted_scopes)
        return {"Authorization": f"Bearer {token}"}

    def test_the_email_changes_from_the_button_of_the_link(self, client):
        user = Accounts.registered()
        store, cache = FakeAccountStore(user), ExpiringRedis()

        with account(store, cache) as mail:
            response = client.patch("/v1/profile/settings/email", headers=self.bearer(user),
                                    json={"email": TYPED_NEW_EMAIL})
            assert response.status_code == 200
            assert response.json()["data"] == {"pending": True}
            assert store.user.email == OLD_EMAIL

            [approval] = sent_emails(mail)
            link = f"/email/confirm/{confirmation_token_of(approval)}"
            page = client.get(link)
            assert page.status_code == 200
            assert '<form method="post"' in page.text
            assert store.user.email == OLD_EMAIL

            page = client.post(link)

        assert page.status_code == 200
        assert "Your DualityVPN account now uses the new email." in page.text
        assert store.user.email == NEW_EMAIL

    def test_the_access_log_does_not_get_the_token(self, client, caplog):
        user = Accounts.registered()
        store, cache = FakeAccountStore(user), ExpiringRedis()

        with account(store, cache) as mail, caplog.at_level(logging.INFO, logger="uvicorn.access"):
            client.patch("/v1/profile/settings/email", headers=self.bearer(user), json={"email": TYPED_NEW_EMAIL})
            [approval] = sent_emails(mail)
            confirmation_token = confirmation_token_of(approval)
            client.get(f"/email/confirm/{confirmation_token}")
            client.post(f"/email/confirm/{confirmation_token}")

        assert '"GET /email/confirm/*** HTTP' in caplog.text
        assert '"POST /email/confirm/*** HTTP' in caplog.text
        assert confirmation_token not in caplog.text

    def test_an_invalid_email_is_a_400(self, client):
        user = Accounts.registered()

        with account(FakeAccountStore(user), ExpiringRedis()) as mail:
            response = client.patch("/v1/profile/settings/email", headers=self.bearer(user),
                                    json={"email": "not-an-email"})

        assert response.status_code == 400
        assert response.json()["errors"][0]["detail"] == "Invalid email"
        mail.raise_background.assert_not_awaited()
