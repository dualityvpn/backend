"""Regression tests: signing up with an already registered email.

Bug (found by Android E2E against production): the raw email was used as an
unescaped, unanchored ``$regex`` in ``find_user_by_email``, so plus-addressed
emails (``user+tag@host``) never matched themselves. Sign up then skipped the
"already exists" branch and inserted a duplicate account with a fresh password
hash and ``email_approved=False`` — observed as "re-registration succeeds and
resets the confirmation flag".

Expected behavior covered here:
- existing email + correct password -> login-like response, account untouched;
- existing email + wrong password   -> 409 conflict, account untouched;
- email confirmation state is never mutated by either path;
- ``find_user_by_email`` matches the exact email only (escaped + anchored).
"""

import re
from unittest.mock import AsyncMock, patch

import pytest


from model.account import UserAccount
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.auth.exceptions import BaseSignUpException
from usecases.api.auth.signup.request import SignUpRequest
from usecases.api.auth.signup.usecase import SignUpUseCase

EMAIL = "android-e2e@example.com"
PASSWORD = "DualityE2e2026!"


def make_existing_user(confirmed: bool = True) -> UserAccount:
    return UserAccount.new(
        email=EMAIL,
        plain_password=PASSWORD,
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
        must_complete_challenge=not confirmed,
    )


def make_request(password: str = PASSWORD) -> SignUpRequest:
    return SignUpRequest(
        email=EMAIL,
        password=password,
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
    )


def signup_environment(existing_user: UserAccount):
    """Patch every collaborator SignUpUseCase touches; return the patchers."""
    return (
        patch('usecases.api.auth.signup.usecase.Settings'),
        patch('usecases.api.auth.signup.usecase.get_user_storage'),
        patch('usecases.api.auth.signup.usecase.cache_storage'),
        patch('usecases.api.auth.signup.usecase.SendEmailEvent'),
        patch('usecases.api.auth.signup.usecase.get_herald'),
        patch('usecases.api.auth.base.get_session_storage'),
        patch(
            'usecases.api.auth.base.BaseAuthUseCase.find_user_by_email',
            new=AsyncMock(return_value=existing_user),
        ),
    )


@pytest.mark.asyncio
async def test_reregistration_with_correct_password_behaves_like_login():
    user = make_existing_user(confirmed=True)
    original_hash = user.vapid_password

    env = signup_environment(user)
    with env[0] as mock_settings, env[1] as mock_user_storage, \
            env[2] as mock_cache, env[3] as mock_email, env[4], env[5] as mock_session_storage, env[6]:
        mock_settings.SIGNUP_ENABLED = True
        user_storage = AsyncMock()
        mock_user_storage.return_value = user_storage
        session_storage = AsyncMock()
        mock_session_storage.return_value = session_storage

        response = await SignUpUseCase().execute(make_request())

        assert not response.has_errors(), response.errors
        assert response.value.access_token
        assert response.value.refresh_token
        assert response.value.require_challenge is False

        # No account document is created or rewritten
        user_storage.create.assert_not_awaited()
        user_storage.update.assert_not_awaited()
        # Only a session is created, exactly as on login
        session_storage.create.assert_awaited_once()
        # No confirmation challenge is re-issued
        mock_cache.assert_not_called()
        mock_email.raise_background.assert_not_called()

        # Credentials and confirmation state are untouched
        assert user.vapid_password == original_hash
        assert user.email_approved is True
        assert user.waiting_for_approval is False


@pytest.mark.asyncio
async def test_reregistration_with_wrong_password_is_conflict_error():
    user = make_existing_user(confirmed=True)
    original_hash = user.vapid_password

    env = signup_environment(user)
    with env[0] as mock_settings, env[1] as mock_user_storage, \
            env[2] as mock_cache, env[3] as mock_email, env[4], env[5] as mock_session_storage, env[6]:
        mock_settings.SIGNUP_ENABLED = True
        user_storage = AsyncMock()
        mock_user_storage.return_value = user_storage
        session_storage = AsyncMock()
        mock_session_storage.return_value = session_storage

        response = await SignUpUseCase().execute(make_request(password="Wr0ngPassword!"))

        assert response.has_errors()
        error = response.get_error()
        assert isinstance(error, BaseSignUpException)
        assert error.status == 409
        assert error.message == "User already exists"

        # Nothing is created, mutated or emailed
        user_storage.create.assert_not_awaited()
        user_storage.update.assert_not_awaited()
        session_storage.create.assert_not_awaited()
        mock_cache.assert_not_called()
        mock_email.raise_background.assert_not_called()

        # Password is NOT overwritten, confirmation state is NOT reset
        assert user.vapid_password == original_hash
        assert user.email_approved is True
        assert user.waiting_for_approval is False


@pytest.mark.asyncio
async def test_reregistration_of_unconfirmed_account_keeps_pending_state():
    user = make_existing_user(confirmed=False)
    original_hash = user.vapid_password

    env = signup_environment(user)
    with env[0] as mock_settings, env[1] as mock_user_storage, \
            env[2] as mock_cache, env[3] as mock_email, env[4], env[5] as mock_session_storage, env[6]:
        mock_settings.SIGNUP_ENABLED = True
        user_storage = AsyncMock()
        mock_user_storage.return_value = user_storage
        mock_session_storage.return_value = AsyncMock()

        response = await SignUpUseCase().execute(make_request())

        assert not response.has_errors(), response.errors
        # The pending challenge is reported but not re-issued or reset
        assert response.value.require_challenge is True
        mock_cache.assert_not_called()
        mock_email.raise_background.assert_not_called()
        user_storage.create.assert_not_awaited()
        user_storage.update.assert_not_awaited()

        assert user.vapid_password == original_hash
        assert user.email_approved is False
        assert user.waiting_for_approval is True


@pytest.mark.asyncio
async def test_find_user_by_email_matches_exact_email_only():
    """Root cause regression: the lookup regex must be escaped and anchored."""

    async def pattern_for(email: str) -> str:
        with patch('usecases.api.auth.base.get_user_storage') as mock_storage:
            storage = AsyncMock()
            storage.get_single = AsyncMock(return_value=None)
            mock_storage.return_value = storage

            await BaseAuthUseCase.find_user_by_email(email)

            spec = storage.get_single.await_args.kwargs["spec"]
            email_expr = next(
                unit["email"] for unit in spec.build_query()["$and"] if "email" in unit
            )
            assert email_expr["$options"] == "i"
            return email_expr["$regex"]

    # Plus-addressed email (the Android E2E account shape) matches itself
    pattern = await pattern_for(EMAIL)
    assert re.search(pattern, EMAIL, re.IGNORECASE)
    # ...but is anchored: no substring / superstring matches
    assert not re.search(pattern, f"x{EMAIL}", re.IGNORECASE)
    assert not re.search(pattern, f"{EMAIL}.evil.host", re.IGNORECASE)

    # Unanchored lookups used to match other users' emails
    pattern = await pattern_for("ann@mail.com")
    assert not re.search(pattern, "joann@mail.com", re.IGNORECASE)
    # Case-insensitive exact match still works
    assert re.search(pattern, "Ann@Mail.com", re.IGNORECASE)
    # An address stored with whitespace around it is found by its trimmed form
    assert re.search(pattern, "  Ann@Mail.com \n", re.IGNORECASE)
    assert not re.search(pattern, "ann @mail.com", re.IGNORECASE)
