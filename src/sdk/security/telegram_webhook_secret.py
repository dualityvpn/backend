"""The rule a Telegram webhook secret meets: 32-256 characters of A-Z, a-z, 0-9, _ and -."""
import re

_WEBHOOK_SECRET = re.compile(r"[A-Za-z0-9_-]{32,256}")


def is_usable_webhook_secret(secret: str) -> bool:
    return bool(_WEBHOOK_SECRET.fullmatch(secret))
