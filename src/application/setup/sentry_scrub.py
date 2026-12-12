"""Secrets in URL paths (subscription token, bot token) and the webhook secret header, kept out of Sentry."""
import re
from typing import Any

from sdk.security.telegram_log_redaction import BOT_TOKEN_IN_URL, REDACTED
from sdk.security.telegram_webhook_secret import is_usable_webhook_secret

_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (BOT_TOKEN_IN_URL, REDACTED),
    (re.compile(r"/v1/sub/[A-Za-z0-9_-]+"), "/v1/sub/***"),
)
# Deep enough for any event the SDK builds; a guard against a self-referencing structure.
_MAX_DEPTH = 12
MASK = "[Filtered]"
# Keys (header names) whose value is a secret whatever it looks like.
_SECRET_KEYS = ("x-telegram-bot-api-secret-token",)


def _webhook_secret() -> str:
    try:
        from settings import Settings
        secret = str(Settings.TELEGRAM_WEBHOOK_SECRET or "")
    except Exception:  # noqa
        return ""
    # Only a usable secret: a short value would mask unrelated text.
    return secret if is_usable_webhook_secret(secret) else ""


def scrub_text(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    secret = _webhook_secret()
    if secret and secret in text:
        text = text.replace(secret, MASK)
    return text


def _is_secret_key(key) -> bool:
    return isinstance(key, str) and key.strip().lower().replace("_", "-") in _SECRET_KEYS


def _is_secret_pair(item: Any) -> bool:
    """A header as a [name, value] pair whose name is a secret one."""
    if not isinstance(item, (list, tuple)) or len(item) != 2:
        return False
    return _is_secret_key(item[0])


def _scrub_dict(value: dict, depth: int) -> dict:
    for key in list(value.keys()):
        item = value.pop(key)
        item = MASK if _is_secret_key(key) else scrub(item, depth + 1)
        value[scrub_text(key) if isinstance(key, str) else key] = item
    return value


def _scrub_list(value: list, depth: int) -> list:
    for index, item in enumerate(value):
        if _is_secret_pair(item):
            value[index] = type(item)([item[0], MASK])
        else:
            value[index] = scrub(item, depth + 1)
    return value


def scrub(value: Any, depth: int = 0) -> Any:
    """``value`` with the secrets removed from every string in it, keys included (rewritten in place where possible)."""
    if depth > _MAX_DEPTH:
        return value
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return _scrub_dict(value, depth)
    if isinstance(value, list):
        return _scrub_list(value, depth)
    if isinstance(value, tuple):
        return tuple(scrub(item, depth + 1) for item in value)
    return value


def scrub_event(event: dict | None, hint: Any = None) -> dict | None:
    """``before_send`` / ``before_send_transaction``."""
    return scrub(event) if event is not None else None


def scrub_breadcrumb(crumb: dict | None, hint: Any = None) -> dict | None:
    """``before_breadcrumb``."""
    return scrub(crumb) if crumb is not None else None
