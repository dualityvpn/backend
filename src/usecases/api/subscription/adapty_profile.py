"""
An Adapty profile for every account.

Adapty creates profiles from its mobile SDK on first app launch, so an account that
only ever used the website has none until Adapty makes one from a purchase. This
module makes the profile exist from registration on. It is hardening: it is NOT a
proven fix for a website purchase that Adapty did not record.

Two entry points:
  * ``schedule_adapty_profile`` - called once per new account from sign-up. It only
    enqueues a background job, within a short timeout; sign-up guards the call
    (``BaseAuthUseCase.account_registered``), so it can neither fail nor noticeably
    delay sign-up.
  * ``ensure_adapty_profile`` - the idempotent call itself, used by the background
    job (which retries a few times).
"""
import asyncio
from uuid import UUID

from adapters.adapty.client import AdaptyClient
from sdk.settings import parse_boolean
from settings import Settings

# How long sign-up may wait for the job to be queued (a Redis round trip).
SCHEDULE_TIMEOUT_SECONDS = 2.0


def adapty_profile_sync_enabled() -> bool:
    # Read through parse_boolean here as well: the deploy branches carry their own
    # src/settings.py, and a Vault string "false" must never switch this on if that
    # file does not declare the switch in BOOLEAN_SETTINGS.
    return parse_boolean(Settings.ADAPTY_PROFILE_SYNC_ENABLED) and bool(Settings.ADAPTY_SECRET_KEY)


async def schedule_adapty_profile(user_id: UUID) -> bool:
    """
    Queue creation of the account's Adapty profile.

    Returns:
        True if the job was queued, False if the feature is off

    Raises:
        Exception: If the job could not be queued in time; the caller guards sign-up
    """
    if not adapty_profile_sync_enabled():
        return False
    from tasks.adapty.ensure_profile import EnsureAdaptyProfileEvent, EnsureAdaptyProfilePayload
    await asyncio.wait_for(
        EnsureAdaptyProfileEvent.raise_background(EnsureAdaptyProfilePayload(user_id=user_id)),
        timeout=SCHEDULE_TIMEOUT_SECONDS,
    )
    return True


async def ensure_adapty_profile(user_id: UUID) -> bool:
    """
    Make sure the account has an Adapty profile. Idempotent.

    Returns:
        True if Adapty confirmed the profile (new or already there), False if the
        feature is off

    Raises:
        ApplicationError: If Adapty could not be reached or refused the request
    """
    if not adapty_profile_sync_enabled():
        return False
    client = AdaptyClient(
        secret_key=Settings.ADAPTY_SECRET_KEY,
        environment=Settings.ENVIRONMENT,
    )
    try:
        await client.create_profile(user_id)
        return True
    finally:
        await client.close()
