"""Account writers store their own fields and keep what another writer stored meanwhile."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


from tests.telegram.telegram_fakes import telegram_user
from tests.fakes.accounts import FakeAccountStore
from tests.fakes.locks import FakeLock
from model.account import DevicePlatform
from sdk.security.model import Token

CONCURRENT_SOURCE = "stored-meanwhile"


class RacingStore(FakeAccountStore):
    """Another writer stores a signup source right after each read."""

    async def get_single(self, spec=None, sort=None):
        user = await super().get_single(spec=spec, sort=sort)
        self.doc["signup_source"] = CONCURRENT_SOURCE
        return user


def access_token(user) -> Token:
    return Token(exp=0, jwt_string="x", scopes=[], user_id=user.uuid)


class TestAccountWritesKeepConcurrentFields:

    @pytest.mark.asyncio
    async def test_ban_keeps_a_concurrent_field(self):
        from usecases.api.admin.users.ban import BanReason, BanUserRequest, BanUserUseCase
        store = RacingStore(telegram_user())
        with patch("usecases.api.admin.users.ban.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=MagicMock(update_custom=AsyncMock())), \
                patch("usecases.api.admin.users.ban.DMELock", FakeLock.factory()), \
                patch("interfaces.vpn.access_revocation.UserAccessRevocation") as revoker:
            revoker.return_value.revoke = AsyncMock()
            await BanUserUseCase().execute(BanUserRequest(user_id=store.user.uuid, reason=BanReason.ADMIN_BAN,
                                                          send_mail=False))
        assert store.user.is_suspended is True
        assert store.user.signup_source == CONCURRENT_SOURCE

    @pytest.mark.asyncio
    async def test_deactivation_keeps_a_concurrent_field(self):
        from usecases.api.admin.users.ban import BanReason, BanUserRequest, BanUserUseCase
        user = telegram_user()
        user.subscription_token = "t" * 43
        store = RacingStore(user)
        with patch("usecases.api.admin.users.ban.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=MagicMock(update_custom=AsyncMock())), \
                patch("usecases.api.admin.users.ban.DMELock", FakeLock.factory()), \
                patch("interfaces.vpn.access_revocation.UserAccessRevocation") as revoker:
            revoker.return_value.revoke = AsyncMock()
            await BanUserUseCase().execute(BanUserRequest(user_id=user.uuid, reason=BanReason.DEACTIVATION))
        assert store.user.is_active is False
        assert store.user.subscription_token is None
        assert store.user.telegram_id == user.telegram_id
        assert store.user.signup_source == CONCURRENT_SOURCE

    @pytest.mark.asyncio
    async def test_unban_keeps_a_concurrent_field(self):
        from usecases.api.admin.users.unban import UnbanUserRequest, UnbanUserUseCase
        store = RacingStore(telegram_user(is_suspended=True))
        with patch("usecases.api.admin.users.unban.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch("usecases.api.admin.users.unban.DMELock", FakeLock.factory()):
            await UnbanUserUseCase().execute(UnbanUserRequest(user_id=store.user.uuid))
        assert store.user.is_suspended is False
        assert store.user.signup_source == CONCURRENT_SOURCE

    @pytest.mark.asyncio
    async def test_change_of_email_keeps_a_concurrent_field(self):
        from tests.fakes.redis import FakeRedis
        from usecases.api.profile.edit.email import usecase as email_module
        from usecases.api.profile.edit.email.models import PendingEmailChange
        from usecases.api.profile.edit.email.request import ChangeEmailRequest, ConfirmEmailChangeRequest
        store = RacingStore(telegram_user())
        cache = FakeRedis()
        with patch("usecases.api.profile.base.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch.object(email_module.BaseAuthUseCase, "find_user_by_email", new=AsyncMock(return_value=None)), \
                patch.object(email_module, "cache_storage", return_value=cache), \
                patch.object(email_module, "ask_email_change_approval", new=AsyncMock(return_value=True)), \
                patch.object(email_module, "SendEmailEvent") as mail:
            mail.raise_background = AsyncMock()
            await email_module.ChangeEmailUseCase().execute(
                ChangeEmailRequest(token=access_token(store.user), email="new@example.com")
            )
            confirmation_token = cache.data[PendingEmailChange.account_key(store.user.uuid)]
            await email_module.ConfirmEmailChangeUseCase().execute(
                ConfirmEmailChangeRequest(confirmation_token=confirmation_token)
            )
        assert store.user.email == "new@example.com"
        assert store.user.signup_source == CONCURRENT_SOURCE

    @pytest.mark.asyncio
    async def test_accepting_the_policies_keeps_a_concurrent_field(self):
        from usecases.api.profile.privacy.request import AcceptTermsRequest
        from usecases.api.profile.privacy.usecase import AcceptTermsUseCase
        user = telegram_user()
        user.legal_info.is_accepted_tos = False
        user.legal_info.is_accepted_privacy_policy = False
        user.legal_info.is_accepted_bandwidth_policy = False
        store = RacingStore(user)
        with patch("usecases.api.auth.base.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store):
            response = await AcceptTermsUseCase().execute(AcceptTermsRequest(
                is_accepted_tos=True, is_accepted_privacy_policy=True, is_accepted_bandwidth_policy=True,
                token=access_token(user),
            ))
        assert not response.errors
        assert store.user.legal_info.is_accepted_tos is True
        assert store.user.legal_info.is_accepted_privacy_policy is True
        assert store.user.legal_info.is_accepted_bandwidth_policy is True
        assert store.user.signup_source == CONCURRENT_SOURCE

    @pytest.mark.asyncio
    async def test_registering_a_device_keeps_a_concurrent_field(self):
        from usecases.api.profile.device.request import AddDeviceIDRequest
        from usecases.api.profile.device.usecase import AddDeviceIDUseCase
        store = RacingStore(telegram_user())
        store.list = AsyncMock(return_value=[])
        with patch("usecases.api.profile.device.usecase.get_user_storage", return_value=store), \
                patch("usecases.api.profile.base.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store):
            await AddDeviceIDUseCase().execute(AddDeviceIDRequest(
                token=access_token(store.user), platform=DevicePlatform.APPLE, device_id="device-1",
            ))
        assert [device.device_id for device in store.user.devices] == ["device-1"]
        assert store.user.signup_source == CONCURRENT_SOURCE
