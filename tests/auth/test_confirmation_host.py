"""Regression tests: the sign-up confirmation ("challenge") link host.

Bug (found by Android E2E against the test/dev stack): a sign-up that registered
against the test API received a confirmation email whose challenge URL pointed at
the *prod* host (``vpn.example.org``), which returns 403 for test-stack tokens. So
test-stack accounts could never confirm their email and every email-confirm-gated
flow (VPN connect) stayed blocked on dev/test.

Root cause: ``sign_up_challenge`` hardcoded the link host to ``Settings.APP_DOMAIN``,
a value shared with the email sender / proxy URLs, so it could not be steered
per environment independently of those.

Fix: the link host now comes from ``Settings.CONFIRMATION_BASE_URL`` (a per-env,
Vault-overridable value), falling back to ``APP_DOMAIN`` only when unset. These
tests assert the link uses the configured per-env host, not a hardcoded prod host.
"""

from unittest.mock import AsyncMock, patch

import pytest


from usecases.api.auth.signup.usecase import SignUpUseCase
from tests.fakes.accounts import Accounts


async def issue_challenge_link(
    confirmation_base_url: str,
    app_domain: str = "vpn.example.org",
) -> str:
    """Run sign_up_challenge with the given settings; return the emailed link."""
    user = Accounts.registered(email="confirm-host-e2e@example.com", must_complete_challenge=True)
    with patch('sdk.web.public_url.Settings') as mock_settings, \
            patch('usecases.api.auth.signup.usecase.cache_storage') as mock_cache, \
            patch('usecases.api.auth.signup.usecase.SendEmailEvent') as mock_email, \
            patch('usecases.api.auth.signup.usecase.MessageFactory') as mock_factory:
        mock_settings.CONFIRMATION_BASE_URL = confirmation_base_url
        mock_settings.APP_DOMAIN = app_domain
        mock_cache.return_value = AsyncMock()
        mock_email.raise_background = AsyncMock()
        welcome = AsyncMock(return_value="msg")
        mock_factory.return_value.welcome = welcome

        await SignUpUseCase.sign_up_challenge(user)

        welcome.assert_awaited_once()
        return welcome.await_args.kwargs["activation_link"]


@pytest.mark.asyncio
async def test_challenge_link_uses_configured_per_env_host():
    """The test stack's own host is used, NOT the hardcoded prod host."""
    link = await issue_challenge_link(
        confirmation_base_url="t.staging.example.com",
        app_domain="vpn.example.org",
    )
    assert link.startswith("https://t.staging.example.com/challenge/")
    # The prod host must never leak into a test-stack confirmation link.
    assert "vpn.example.org" not in link


@pytest.mark.asyncio
async def test_challenge_link_falls_back_to_app_domain_when_unset():
    """With no CONFIRMATION_BASE_URL configured, legacy APP_DOMAIN is used."""
    link = await issue_challenge_link(
        confirmation_base_url="",
        app_domain="vpn.example.org",
    )
    assert link.startswith("https://vpn.example.org/challenge/")


@pytest.mark.asyncio
async def test_challenge_link_host_is_not_hardcoded():
    """Changing only the configured host changes the emitted link host."""
    staging = await issue_challenge_link(confirmation_base_url="t.staging.example.com")
    production = await issue_challenge_link(confirmation_base_url="t.example.com")

    assert "t.staging.example.com" in staging and "t.example.com" not in staging
    assert "t.example.com" in production and "t.staging.example.com" not in production
