"""
Login with Telegram and the account behind it.

- a Telegram user gets an ordinary account without a real email, also while the
  email sign-up form is switched off (SIGNUP_ENABLED);
- policies are recorded only when the client says they were accepted;
- such an account is never sent email;
- deactivating the account frees the Telegram identity.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from pydantic import ValidationError


from adapters.notifications.email_adapter import EmailMessage, EmailRecipient, HTMLContent
from model.account import AccessScopes
from model.account.account import ProfileTier, is_deliverable_email, telegram_placeholder_email
from tasks.notifications.send_mail import SendEmailEvent, SendEmailEventObserver
from usecases.api.admin.users.ban import BanReason, BanUserRequest, BanUserUseCase
from usecases.api.auth.telegram_auth.request import EnsureTelegramAccountRequest, TelegramLoginRequest
from usecases.api.auth.telegram_auth.usecase import EnsureTelegramAccountUseCase, TelegramLoginUseCase
from tests.telegram.telegram_fakes import TELEGRAM_ID, FakeUserStorage, make_init_data
from tests.fakes.accounts import FakeAccountStore
from tests.fakes.locks import FakeLock
from tests.telegram.bot_fakes import BASE, telegram_account, telegram_environment


class TestLoginWithTelegram:

    @pytest.mark.asyncio
    async def test_first_login_creates_an_ordinary_free_account_while_signup_is_disabled(self):
        storage = FakeUserStorage()
        with telegram_environment(storage, signup_enabled=False) as env:
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        assert not response.errors, response.errors
        (user,) = storage.created
        assert user.telegram_id == TELEGRAM_ID
        assert user.language_code == "ru"
        assert user.email == f"tg{TELEGRAM_ID}@telegram.invalid"
        assert user.has_deliverable_email is False
        assert user.tier.tier == ProfileTier.FREE
        assert user.tier.is_premium is False
        assert user.is_active
        assert not user.is_suspended
        assert user.email_approved is True
        assert user.waiting_for_approval is False
        assert response.value.is_new_account is True
        assert response.value.user_id == user.uuid
        env.registered.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_login_returns_the_normal_token_pair(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        from settings import Settings
        access = jwt.decode(response.value.access_token, Settings.JWT_SECRET, algorithms=["HS256"])
        refresh = jwt.decode(response.value.refresh_token, Settings.JWT_SECRET, algorithms=["HS256"])
        assert access["user_id"] == str(storage.created[0].uuid)
        assert set(access["scopes"]) == {
            AccessScopes.profile_read.value, AccessScopes.profile_write.value, AccessScopes.vpn.value
        }
        assert refresh["scopes"] == [AccessScopes.refresh_scope.value]
        assert response.value.token_type == "Bearer"

    @pytest.mark.asyncio
    async def test_policies_are_not_accepted_unless_the_client_says_so(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        legal = storage.created[0].legal_info
        assert (legal.is_accepted_tos, legal.is_accepted_privacy_policy, legal.is_accepted_bandwidth_policy) == (
            False, False, False
        )
        assert response.value.legal == legal

    @pytest.mark.asyncio
    async def test_policies_the_client_reports_are_stored_on_the_new_account(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            await TelegramLoginUseCase().execute(TelegramLoginRequest(
                init_data=make_init_data(),
                is_accepted_tos=True, is_accepted_privacy_policy=True, is_accepted_bandwidth_policy=True,
            ))

        legal = storage.created[0].legal_info
        assert legal.is_accepted_tos
        assert legal.is_accepted_privacy_policy
        assert legal.is_accepted_bandwidth_policy

    @pytest.mark.asyncio
    async def test_second_login_finds_the_account_and_writes_nothing(self):
        existing = telegram_account(tos=True, privacy=True, bandwidth=True)
        existing.language_code = "ru"
        storage = FakeUserStorage(existing=existing)
        with telegram_environment(storage) as env:
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        assert storage.created == []
        assert storage.updates == []
        assert response.value.is_new_account is False
        assert response.value.user_id == existing.uuid
        env.registered.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_later_acceptance_sets_only_the_accepted_flags(self):
        existing = telegram_account(tos=True)
        existing.language_code = "ru"
        store = FakeAccountStore(existing)
        with telegram_environment(store):
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(
                init_data=make_init_data(), is_accepted_tos=True, is_accepted_privacy_policy=True,
            ))

        assert store.user.legal_info.is_accepted_tos is True
        assert store.user.legal_info.is_accepted_privacy_policy is True
        assert store.user.legal_info.is_accepted_bandwidth_policy is False
        assert response.value.legal.is_accepted_bandwidth_policy is False

    @pytest.mark.asyncio
    async def test_an_acceptance_is_never_withdrawn_by_a_login_without_flags(self):
        existing = telegram_account(tos=True, privacy=True, bandwidth=True)
        existing.language_code = "ru"
        storage = FakeUserStorage(existing=existing)
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        assert storage.updates == []
        assert response.value.legal.is_accepted_tos is True

    @pytest.mark.asyncio
    async def test_a_changed_language_is_remembered(self):
        store = FakeAccountStore(telegram_account())
        with telegram_environment(store):
            await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data(language_code="ru")))

        assert store.user.language_code == "ru"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("init_data", [
        make_init_data(bot_token="1:someone-elses-bot"),
        make_init_data(auth_date=1_600_000_000),
        "garbage",
    ])
    async def test_invalid_init_data_is_refused_and_creates_nothing(self, init_data):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=init_data))

        assert response.errors[0].status == 403
        assert response.errors[0].message == "Invalid Telegram init data"
        assert storage.created == []

    @pytest.mark.asyncio
    async def test_login_is_refused_while_the_bot_token_is_not_configured(self):
        storage = FakeUserStorage()
        with telegram_environment(storage) as env:
            env.usecase_settings.TELEGRAM_CUSTOMER_BOT_TOKEN = ""
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))

        assert response.errors[0].status == 503
        assert storage.created == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("max_age,accepted", [(3600, True), (60, False)])
    async def test_init_data_older_than_the_allowed_age_is_refused(self, max_age, accepted):
        from time import time
        storage = FakeUserStorage()
        with telegram_environment(storage) as env:
            env.usecase_settings.TELEGRAM_INIT_DATA_MAX_AGE = max_age
            response = await TelegramLoginUseCase().execute(
                TelegramLoginRequest(init_data=make_init_data(auth_date=int(time()) - 600))
            )
        assert (not response.errors) is accepted

    @pytest.mark.asyncio
    async def test_login_with_a_non_ascii_hash_is_a_403(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(
                TelegramLoginRequest(init_data="auth_date=1&user=%7B%22id%22%3A1%7D&hash=%D1%8F")
            )
        assert response.errors[0].status == 403


class TestEnsureAccountForTheBot:

    @pytest.mark.asyncio
    async def test_creates_the_account_once(self):
        storage = FakeUserStorage()
        request = EnsureTelegramAccountRequest(telegram_id=TELEGRAM_ID, language_code="en")
        with telegram_environment(storage):
            first = await EnsureTelegramAccountUseCase().execute(request)
            second = await EnsureTelegramAccountUseCase().execute(request)

        assert len(storage.created) == 1
        assert first.value.is_new_account is True
        assert second.value.is_new_account is False
        assert first.value.user_id == second.value.user_id

    def test_a_telegram_id_must_be_a_positive_number(self):
        with pytest.raises(ValueError):
            EnsureTelegramAccountRequest(telegram_id=0)


class TestTelegramAccountsGetNoEmail:

    def test_only_the_placeholder_address_is_undeliverable(self):
        assert is_deliverable_email("user@example.com")
        assert not is_deliverable_email(telegram_placeholder_email(1))
        assert not is_deliverable_email("TG1@Telegram.Invalid ")
        assert not is_deliverable_email(None)

    @staticmethod
    def message(address: str) -> EmailMessage:
        return EmailMessage(
            subject="s",
            sender=EmailRecipient(email="support@example.com"),
            recipients=[EmailRecipient(email=address)],
            html=HTMLContent(raw="<b>x</b>"),
        )

    @pytest.mark.asyncio
    async def test_an_email_to_a_telegram_account_is_never_queued(self):
        scheduler = AsyncMock()
        with patch("tasks.notifications.send_mail.get_scheduler", new=AsyncMock(return_value=scheduler)):
            await SendEmailEvent.raise_background(self.message(telegram_placeholder_email(TELEGRAM_ID)))
        scheduler.enqueue_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_email_to_a_real_address_is_queued_as_before(self):
        scheduler = AsyncMock()
        with patch("tasks.notifications.send_mail.get_scheduler", new=AsyncMock(return_value=scheduler)):
            await SendEmailEvent.raise_background(self.message("user@example.com"))
        scheduler.enqueue_job.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_queued_email_to_a_telegram_account_is_not_sent(self):
        with patch("tasks.notifications.send_mail.MailAdapter") as adapter:
            adapter.return_value.send = AsyncMock()
            event = SendEmailEvent(data=self.message(telegram_placeholder_email(TELEGRAM_ID)))
            await SendEmailEventObserver().handle_event(event)
        adapter.return_value.send.assert_not_awaited()

    def test_an_account_that_set_a_real_email_is_deliverable_again(self):
        user = telegram_account()
        user.email = "real@example.com"
        assert user.has_deliverable_email is True
        assert user.telegram_id == TELEGRAM_ID

    def test_the_placeholder_domain_cannot_be_signed_up_with(self):
        # A ValidationError of the request is answered 400 (application/web/prepare.py).
        from usecases.api.auth.signup.request import SignUpRequest
        with pytest.raises(ValidationError):
            SignUpRequest(
                email=f"tg{TELEGRAM_ID}@telegram.invalid", password="Passw0rd!x",
                is_accepted_tos=True, is_accepted_privacy_policy=True,
            )

    def test_an_email_cannot_be_changed_to_the_placeholder_domain(self):
        # A ValidationError of the request is answered 400 (application/web/prepare.py).
        from sdk.security.model import Token
        from usecases.api.profile.edit.email.request import ChangeEmailRequest
        user = telegram_account()
        with pytest.raises(ValidationError):
            ChangeEmailRequest(
                token=Token(exp=0, jwt_string="x", scopes=[], user_id=user.uuid), email="tg1@Telegram.Invalid",
            )

    @pytest.mark.asyncio
    async def test_password_restore_does_nothing_for_a_placeholder_address(self):
        from usecases.api.auth.restore.request import RestorePasswordRequest
        from usecases.api.auth.restore.usecase import RestorePasswordUseCase
        uc = RestorePasswordUseCase()
        uc.find_user_by_email = AsyncMock(return_value=telegram_account())
        uc.update_user = AsyncMock()
        await uc.execute(RestorePasswordRequest(email=f"tg{TELEGRAM_ID}@telegram.invalid"))
        uc.update_user.assert_not_awaited()


class TestDeactivation:

    @pytest.mark.asyncio
    async def test_deactivation_keeps_the_telegram_id_on_the_dead_account(self):
        """So a later registration of the same Telegram user can be told to be a returning one."""
        user = telegram_account()
        store = FakeAccountStore(user)
        access_storage = MagicMock()
        access_storage.list = AsyncMock(return_value=[])
        access_storage.update_custom = AsyncMock()
        with patch("usecases.api.admin.users.ban.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=access_storage), \
                patch("interfaces.vpn.access_revocation.get_vpn_access_storage", return_value=access_storage), \
                patch("usecases.api.admin.users.ban.DMELock", FakeLock.factory()), \
                patch("tasks.notifications.send_mail.get_scheduler", new=AsyncMock()) as scheduler:
            response = await BanUserUseCase().execute(
                BanUserRequest(user_id=user.uuid, reason=BanReason.DEACTIVATION)
            )

        assert response.value.success is True
        assert store.user.is_active is False
        assert store.user.telegram_id == TELEGRAM_ID
        scheduler.assert_not_awaited()


class TestReturningAfterDeletion:
    """Delete the account, log in again: a new account, but not a second welcome allowance."""

    @staticmethod
    async def login(previous, default_limit_enabled: bool = True):
        storage = FakeUserStorage()
        traffic = MagicMock()
        traffic.return_value.add_package = AsyncMock()
        with telegram_environment(storage) as env, \
                patch(f"{BASE}.BaseTelegramAuthUseCase.find_deactivated_account", new=AsyncMock(return_value=previous)), \
                patch("interfaces.user.traffic.UserTrafficInterface", traffic):
            import usecases.api.auth.telegram_auth.base as base_module
            base_module.Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = default_limit_enabled
            response = await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))
        return response, storage, traffic.return_value.add_package

    @pytest.mark.asyncio
    async def test_a_first_account_gets_the_welcome_package(self):
        response, storage, add_package = await self.login(previous=None)
        assert not response.errors, response.errors
        add_package.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_returning_telegram_user_gets_a_new_account_without_a_second_welcome_package(self):
        previous = telegram_account()
        previous.is_active = False
        response, storage, add_package = await self.login(previous=previous)
        assert not response.errors, response.errors
        (created,) = storage.created
        assert created.uuid != previous.uuid
        assert response.value.is_new_account is True
        add_package.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_lookup_is_for_a_deactivated_account_of_that_telegram_user_newest_first(self):
        storage = MagicMock(get_single=AsyncMock(return_value=None))
        with patch(f"{BASE}.get_user_storage", return_value=storage):
            await TelegramLoginUseCase.find_deactivated_account(TELEGRAM_ID)
        call = storage.get_single.await_args.kwargs
        assert call["spec"].build_query() == {"$and": [{"telegram_id": TELEGRAM_ID}, {"is_active": False}]}
        assert call["sort"] == [("joined_on", -1)]
