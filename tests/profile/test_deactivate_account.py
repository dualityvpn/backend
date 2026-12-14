"""Tests for account deactivation (DELETE /v1/profile).

Regression tests for the bug where a deactivated account stayed `is_active=True`
in the database because the user document was written concurrently from two
places (DeactivateAccountUseCase.update_user and BanUserUseCase) using a full
`replace_one`, causing a lost update.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4


from tests.fakes.accounts import Accounts, FakeUserStore

from model.account import UserAccount
from sdk.security.model import Token
from usecases.api.admin.users.ban import (
    BanUserUseCase,
    BanUserRequest,
    BanReason,
)
from usecases.api.profile.edit.deactivate.usecase import DeactivateAccountUseCase
from usecases.api.profile.edit.deactivate.request import DeactivateAccountRequest
from tests.fakes.locks import FakeLock


def _make_user(**overrides):
    user = MagicMock(spec=UserAccount)
    user.uuid = overrides.get("uuid", uuid4())
    user.email = overrides.get("email", "user@example.com")
    user.is_active = overrides.get("is_active", True)
    user.is_suspended = overrides.get("is_suspended", False)
    user.firebase_uid = overrides.get("firebase_uid", "firebase-uid-123")
    user.telegram_id = None
    return user


def _patch_ban_storage(user_storage):
    """Patch every storage/lock dependency BanUserUseCase touches."""
    access_storage = MagicMock()
    access_storage.list = AsyncMock(return_value=[])  # no VPN accesses -> no remote revoke
    access_storage.update_custom = AsyncMock()

    return [
        patch("usecases.api.admin.users.ban.DMELock.create_lock", return_value=FakeLock()),
        patch("usecases.api.admin.users.ban.get_user_storage", return_value=user_storage),
        patch("usecases.storage.shortcuts.get_user_storage", return_value=user_storage),
        patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=access_storage),
        # node revocation is one shared implementation, used by the ban
        patch("interfaces.vpn.access_revocation.get_vpn_access_storage", return_value=access_storage),
    ]


@pytest.mark.asyncio
class TestBanUserDeactivation:

    async def test_deactivation_persists_is_active_false(self):
        """BanUserUseCase(DEACTIVATION) must persist is_active=False / firebase_uid=None."""
        user = Accounts.with_tier()
        user.firebase_uid = "firebase-uid-123"
        store = FakeUserStore(user)
        patches = _patch_ban_storage(store)
        for p in patches:
            p.start()
        try:
            response = await BanUserUseCase().execute(
                BanUserRequest(user_id=user.uuid, reason=BanReason.DEACTIVATION)
            )
        finally:
            for p in patches:
                p.stop()

        assert not response.has_errors()
        stored = await store.get_single()
        assert stored.is_active is False
        assert stored.firebase_uid is None

    async def test_admin_ban_still_sets_is_suspended(self):
        """Regression: ADMIN_BAN keeps marking the user is_suspended=True."""
        user = Accounts.with_tier()
        store = FakeUserStore(user)
        patches = _patch_ban_storage(store)
        for p in patches:
            p.start()
        try:
            response = await BanUserUseCase().execute(
                BanUserRequest(user_id=user.uuid, reason=BanReason.ADMIN_BAN, send_mail=False)
            )
        finally:
            for p in patches:
                p.stop()

        assert not response.has_errors()
        stored = await store.get_single()
        assert stored.is_suspended is True


@pytest.mark.asyncio
class TestDeactivateAccountUseCase:

    async def test_does_not_write_user_doc_concurrently_with_ban(self):
        """DeactivateAccountUseCase must delegate user-document persistence to
        BanUserUseCase (single writer under the lock) to avoid the lost-update race.
        """
        user = _make_user(is_active=True)
        uc = DeactivateAccountUseCase()
        uc.find_user = AsyncMock(return_value=user)
        uc.find_sessions = AsyncMock(return_value=[])
        uc.update_user = AsyncMock()
        uc.update_session = AsyncMock()

        token = Token(exp=9999999999.0, jwt_string="x", scopes=["profile.write"], user_id=user.uuid)

        with patch(
            "usecases.api.profile.edit.deactivate.usecase.MessageFactory"
        ) as msg_factory, patch(
            "usecases.api.profile.edit.deactivate.usecase.SendEmailEvent"
        ) as send_email, patch(
            "usecases.api.profile.edit.deactivate.usecase.BanUserUseCase"
        ) as ban_uc_cls:
            msg_factory.return_value.account_deactivated = AsyncMock(return_value=MagicMock())
            send_email.raise_background = AsyncMock()
            ban_uc_cls.return_value.execute = AsyncMock()

            response = await uc.__execute__(DeactivateAccountRequest(token=token))

        assert not response.has_errors()
        # The user document must NOT be written from the deactivate use case;
        # BanUserUseCase is the single writer (under the per-user lock).
        uc.update_user.assert_not_called()
        ban_uc_cls.return_value.execute.assert_awaited_once()
