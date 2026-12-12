"""
Validation of Telegram Mini App ``initData``.

Telegram's documented scheme ("Validating data received via the Mini App",
https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app):

    data_check_string = the received fields except ``hash``, as ``key=value``,
                        sorted by key, joined with "\\n"
    secret_key        = HMAC_SHA256(key="WebAppData", message=<bot token>)
    valid when          hex(HMAC_SHA256(key=secret_key, message=data_check_string)) == hash

``auth_date`` (Unix time the data was issued) is part of the signed fields; data
older than the allowed age is refused, so a captured ``initData`` stops working.
"""
import hashlib
import hmac
import json
from time import time
from urllib.parse import parse_qsl

from pydantic import BaseModel, ValidationError

# auth_date may be this far in the future (clock difference with Telegram).
CLOCK_SKEW_SECONDS = 60


class TelegramInitDataError(Exception):
    """``initData`` is malformed, not signed by the bot, or too old."""


class TelegramUser(BaseModel):
    """The ``user`` field of ``initData`` (only what the backend uses)."""
    id: int
    is_bot: bool = False
    language_code: str | None = None


class TelegramInitData(BaseModel):
    """What the backend reads from validated ``initData``. Every field was signed by Telegram."""
    user: TelegramUser
    # The Mini App's start parameter (t.me/<bot>/<app>?startapp=<tag>), when it was opened with one.
    start_param: str | None = None


def read_init_data(
        init_data: str,
        bot_token: str,
        max_age_seconds: int,
        now: float | None = None,
) -> TelegramInitData:
    """
    Check ``initData`` and return what it carries.

    Args:
        init_data: The raw query string from ``Telegram.WebApp.initData``
        bot_token: Token of the bot the Mini App belongs to
        max_age_seconds: How old ``auth_date`` may be
        now: Current Unix time (for tests); the clock when omitted

    Returns:
        The Telegram user the data was signed for, and the start parameter

    Raises:
        TelegramInitDataError: If the data is malformed, has a wrong signature,
            is too old, or carries no (human) user
    """
    if not bot_token:
        raise TelegramInitDataError("bot token is not configured")
    if not init_data:
        raise TelegramInitDataError("initData is empty")

    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as error:
        raise TelegramInitDataError("initData is not a query string") from error
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise TelegramInitDataError("initData repeats a field")

    received_hash = fields.pop("hash", "")
    if not received_hash:
        raise TelegramInitDataError("initData has no hash")

    data_check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    # Bytes: compare_digest refuses a str with non-ASCII characters, and "hash" is the caller's text.
    if not hmac.compare_digest(expected_hash.encode("ascii"), received_hash.lower().encode("utf-8")):
        raise TelegramInitDataError("initData signature does not match")

    # Signed from here on.
    try:
        auth_date = int(fields["auth_date"])
    except (KeyError, ValueError) as error:
        raise TelegramInitDataError("initData has no auth_date") from error
    current = time() if now is None else now
    if auth_date > current + CLOCK_SKEW_SECONDS:
        raise TelegramInitDataError("initData auth_date is in the future")
    if current - auth_date > max_age_seconds:
        raise TelegramInitDataError("initData is too old")

    try:
        user = TelegramUser.model_validate(json.loads(fields["user"]))
    except (KeyError, ValueError, ValidationError) as error:
        raise TelegramInitDataError("initData has no user") from error
    if user.is_bot or user.id <= 0:
        raise TelegramInitDataError("initData user is not a person")
    return TelegramInitData(user=user, start_param=fields.get("start_param") or None)
