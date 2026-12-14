"""POST /v1/admin/user/{user_id}/restore: bring back an account its owner deleted."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


from tests.fakes.accounts import Accounts, FakeAccountStore
from tests.fakes.locks import FakeLock
from model.account import UserAccount
from usecases.api.admin.users.ban import BanReason, BanUserRequest, BanUserUseCase
from usecases.api.admin.users.restore import RestoreUserRequest, RestoreUserUseCase

PASSWORD = "Review-pass-1"
LOOKUP = "usecases.api.auth.base.BaseAuthUseCase.find_user_by_email"


def deleted_user() -> UserAccount:
    user = Accounts.with_tier()
    user.vapid_password = UserAccount.hash_password(PASSWORD)
    user.is_active = False
    return user


async def restore(store: FakeAccountStore, active_with_same_email: UserAccount | None = None):
    with patch("usecases.api.admin.users.restore.get_user_storage", return_value=store), \
            patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
            patch("usecases.api.admin.users.restore.DMELock", FakeLock.factory()), \
            patch(LOOKUP, new=AsyncMock(return_value=active_with_same_email)):
        return await RestoreUserUseCase().execute(RestoreUserRequest(user_id=store.user.uuid))


@pytest.mark.asyncio
class TestRestoreUser:

    async def test_deleted_account_is_active_again(self):
        store = FakeAccountStore(deleted_user())

        response = await restore(store)

        assert not response.has_errors()
        assert response.value.is_active is True
        assert response.value.email == store.user.email
        assert store.user.is_active is True

    async def test_restored_account_logs_in_with_its_password(self):
        user = Accounts.with_tier()
        user.vapid_password = UserAccount.hash_password(PASSWORD)
        user.firebase_uid = "firebase-uid"
        user.subscription_token = "t" * 43
        store = FakeAccountStore(user)
        with patch("usecases.api.admin.users.ban.get_user_storage", return_value=store), \
                patch("usecases.storage.shortcuts.get_user_storage", return_value=store), \
                patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=MagicMock(update_custom=AsyncMock())), \
                patch("usecases.api.admin.users.ban.DMELock", FakeLock.factory()), \
                patch("interfaces.vpn.access_revocation.UserAccessRevocation") as revoker:
            revoker.return_value.revoke = AsyncMock()
            await BanUserUseCase().execute(BanUserRequest(user_id=user.uuid, reason=BanReason.DEACTIVATION))

        response = await restore(store)

        assert not response.has_errors()
        restored = store.user
        assert restored.is_active is True
        assert restored.is_valid_password(PASSWORD)
        assert restored.subscription_token is None
        assert restored.firebase_uid is None

    async def test_refused_while_another_active_account_uses_the_email(self):
        store = FakeAccountStore(deleted_user())
        writes_before = store.writes

        response = await restore(store, active_with_same_email=Accounts.with_tier())

        error = response.get_error()
        assert error.status == 409
        assert store.writes == writes_before
        assert store.user.is_active is False

    async def test_active_account_is_not_restored(self):
        store = FakeAccountStore(Accounts.with_tier())

        response = await restore(store)

        assert response.get_error().status == 400
