"""Firebase sign-in: an e-mail the provider has not verified does not decide which account the caller gets.

Before, a Firebase user made with someone else's address (unverified) was joined to the account
that has that address, or took the address for a new account.
"""
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from model.account import UserAccount
from usecases.api.auth.firebase_auth import usecase as firebase_module
from usecases.api.auth.firebase_auth.identity import FirebaseIdentity
from usecases.api.auth.firebase_auth.request import FirebaseLoginRequest
from usecases.api.auth.firebase_auth.response import FirebaseLoginResponse
from usecases.api.auth.firebase_auth.usecase import FirebaseLoginUseCase
from tests.fakes.accounts import Accounts

EMAIL = Accounts.EMAIL
UID = "firebase-uid-1"
REQUEST = FirebaseLoginRequest(id_token="token", fingerprint="device")


def token_claims(email_verified: bool | None) -> dict:
    """What the Firebase SDK returns for a valid ID token."""
    claims: dict = {"uid": UID, "email": f"  {EMAIL.upper()} "}
    if email_verified is not None:
        claims["email_verified"] = email_verified
    return claims


@contextmanager
def sign_in(claims: dict, by_uid: UserAccount | None = None, by_email: UserAccount | None = None):
    """A sign-in with these token claims; ``by_uid`` / ``by_email`` are the accounts the lookups find."""
    lock = AsyncMock()
    lock.owned.return_value = True
    store = AsyncMock()
    with patch.object(firebase_module.auth, "verify_id_token", return_value=claims), \
            patch.object(firebase_module, "DMELock") as locks, \
            patch.object(firebase_module, "get_user_storage", return_value=store), \
            patch.object(firebase_module, "get_herald", return_value=AsyncMock()), \
            patch.object(firebase_module.Settings, "TRAFFIC_DEFAULT_LIMIT_ENABLED", False), \
            patch.object(FirebaseLoginUseCase, "find_user_by_firebase_uid", new=AsyncMock(return_value=by_uid)), \
            patch.object(FirebaseLoginUseCase, "find_user_by_email", new=AsyncMock(return_value=by_email)), \
            patch.object(FirebaseLoginUseCase, "account_registered", new=AsyncMock()), \
            patch.object(FirebaseLoginUseCase, "create_session",
                         new=AsyncMock(return_value=MagicMock(uuid="session", scopes=[]))), \
            patch.object(FirebaseLoginUseCase, "create_refresh_token", new=MagicMock(return_value="refresh")), \
            patch.object(FirebaseLoginUseCase, "create_access_token", new=MagicMock(return_value="access")):
        locks.create_lock.return_value = lock
        yield store


@pytest.mark.asyncio
class TestIdentityOfAToken:

    @pytest.mark.parametrize("claim, verified", [(True, True), (False, False), (None, False), ("true", False)])
    async def test_the_e_mail_counts_as_verified_only_when_the_token_says_true(self, claim, verified):
        with sign_in(token_claims(claim)):
            identity = await FirebaseLoginUseCase().verify_token("token")

        assert identity == FirebaseIdentity(uid=UID, email=EMAIL, email_verified=verified)


@pytest.mark.asyncio
class TestUnverifiedEmail:

    async def test_it_is_not_joined_to_the_account_with_that_address(self):
        account = Accounts.registered()

        with sign_in(token_claims(False), by_email=account) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        error = response.get_error()
        assert error.status == 403
        assert error.message == "The e-mail of this sign-in is not verified"
        assert account.firebase_uid is None
        store.update.assert_not_awaited()
        store.create.assert_not_awaited()

    async def test_it_does_not_take_the_address_for_a_new_account(self):
        with sign_in(token_claims(False)) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        assert response.get_error().status == 403
        store.create.assert_not_awaited()

    async def test_a_token_without_the_claim_is_refused_too(self):
        with sign_in(token_claims(None), by_email=Accounts.registered()) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        assert response.get_error().status == 403
        store.update.assert_not_awaited()

    async def test_an_account_already_tied_to_this_firebase_user_still_signs_in(self):
        account = Accounts.registered(firebase_uid=UID)

        with sign_in(token_claims(False), by_uid=account) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        assert not response.has_errors()
        assert response.value == FirebaseLoginResponse(access_token="access", refresh_token="refresh")
        store.update.assert_not_awaited()


@pytest.mark.asyncio
class TestVerifiedEmail:

    async def test_it_is_joined_to_the_account_with_that_address(self):
        account = Accounts.registered()

        with sign_in(token_claims(True), by_email=account) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        assert not response.has_errors()
        assert account.firebase_uid == UID
        store.update.assert_awaited_once()

    async def test_it_makes_a_new_account(self):
        with sign_in(token_claims(True)) as store:
            response = await FirebaseLoginUseCase().execute(REQUEST)

        assert not response.has_errors()
        [created] = [call.args[0] for call in store.create.await_args_list]
        assert (created.email, created.firebase_uid) == (EMAIL, UID)
