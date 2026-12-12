import logging

from .herald import get_herald


async def alert(logger: logging.Logger, marker: str, text: str, **fields) -> None:
    """
    Something a person must act on: an ERROR log with a fixed ``marker`` (Sentry
    and Logstash pick it up when configured) and the herald channel (when
    TELEGRAM_HERALD_ENABLED). Never raises.
    """
    details = " ".join(f"{name}={value}" for name, value in fields.items())
    logger.error("%s: %s %s", marker, text, details)
    try:
        lines = "\n".join(f"{name}: {value}" for name, value in fields.items())
        await get_herald().send_server_event(f"{marker}: {text}\n{lines}")
    except Exception:  # noqa
        pass
