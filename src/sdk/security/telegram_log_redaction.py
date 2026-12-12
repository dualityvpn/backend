"""Keeps the bot token, part of every Bot API URL, out of the logs of the HTTP client (whatever its level)."""
import logging
import re

BOT_TOKEN_IN_URL = re.compile(r"/bot\d+:[A-Za-z0-9_-]+")
REDACTED = "/bot***"
HTTP_CLIENT_LOGGERS = ("httpx", "httpcore")


def redact_bot_token(text: str) -> str:
    """The text with the token of any Bot API URL in it replaced."""
    return BOT_TOKEN_IN_URL.sub(REDACTED, text)


class BotTokenRedactionFilter(logging.Filter):
    """Rewrites a log record so that no Bot API URL in it carries a token. Never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            if BOT_TOKEN_IN_URL.search(message):
                record.msg, record.args = redact_bot_token(message), None
        except Exception:  # noqa
            pass
        return True


def install_bot_token_redaction() -> None:
    """Put the filter on the HTTP client loggers. Safe to call any number of times."""
    for name in HTTP_CLIENT_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, BotTokenRedactionFilter) for f in logger.filters):
            logger.addFilter(BotTokenRedactionFilter())
