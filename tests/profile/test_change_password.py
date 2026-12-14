"""PATCH /v1/profile/settings/password: the current password must be the account's password."""
from unittest.mock import AsyncMock, patch

import pytest


from model.account import UserAccount
from sdk.security.model import Token
from usecases.api.profile.exceptions import BasePasswordChangeException
from usecases.api.profile.edit.password.request import ChangePasswordRequest
from usecases.api.profile.edit.password.usecase import ChangePasswordUseCase
from tests.fakes.accounts import Accounts

CURRENT_PASSWORD = Accounts.PASSWORD
NEW_PASSWORD = "New-pass-2026"


def make_request(user: UserAccount, current_password: str, new_password: str = NEW_PASSWORD) -> ChangePasswordRequest:
    return ChangePasswordRequest(
        token=Token(exp=0, jwt_string="x", scopes=[], user_id=user.uuid),
        password=current_password,
        new_password=new_password,
        confirm_password=new_password,
    )


async def change_password(user: UserAccount, request: ChangePasswordRequest):
    update_user = AsyncMock()
    with patch.object(ChangePasswordUseCase, "find_user", new=AsyncMock(return_value=user)), \
            patch.object(ChangePasswordUseCase, "update_user", new=update_user), \
            patch("usecases.api.profile.edit.password.usecase.MessageFactory") as factory, \
            patch("usecases.api.profile.edit.password.usecase.SendEmailEvent") as email:
        factory.return_value.password_changed = AsyncMock()
        email.raise_background = AsyncMock()
        response = await ChangePasswordUseCase().execute(request)
    return response, update_user


@pytest.mark.asyncio
class TestChangePassword:

    async def test_wrong_current_password_is_rejected(self):
        user = Accounts.registered()
        original_hash = user.vapid_password

        response, update_user = await change_password(user, make_request(user, current_password="Wrong-pass-1"))

        error = response.get_error()
        assert isinstance(error, BasePasswordChangeException)
        assert error.status == 400
        assert error.message == "Invalid current password"
        update_user.assert_not_awaited()
        assert user.vapid_password == original_hash

    async def test_correct_current_password_changes_the_password(self):
        user = Accounts.registered()

        response, update_user = await change_password(user, make_request(user, current_password=CURRENT_PASSWORD))

        assert not response.has_errors()
        update_user.assert_awaited_once()
        assert user.is_valid_password(NEW_PASSWORD)
        assert not user.is_valid_password(CURRENT_PASSWORD)

    async def test_same_password_is_rejected(self):
        user = Accounts.registered()

        response, update_user = await change_password(
            user, make_request(user, current_password=CURRENT_PASSWORD, new_password=CURRENT_PASSWORD)
        )

        error = response.get_error()
        assert error.status == 400
        assert error.message == "Same password provided"
        update_user.assert_not_awaited()

    async def test_mismatched_confirmation_is_a_400(self):
        user = Accounts.registered()
        request = make_request(user, current_password=CURRENT_PASSWORD)
        request.confirm_password = "Other-pass-3"

        response, update_user = await change_password(user, request)

        assert response.get_error().status == 400
        update_user.assert_not_awaited()
