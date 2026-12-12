import os
import logging
import logging.config   # noqa
from logging_conf import get_logging_config
from settings import Settings
from application.setup.sentry_scrub import scrub_breadcrumb, scrub_event

LOGGING_INITED: bool = False

# Custom denylist to scrub PII from Sentry events
CUSTOM_DENYLIST = [
    "account",
    "account_id",
    "device_id",
    "device_token",
    "token",
    "email",
    "recipients",
    "password",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "authorization",
]

# Noisy loggers that should only send ERROR+ to Sentry
NOISY_LOGGERS = ["TrafficHeartbeat", "httpx"]


def _before_send(event, hint):
    """Filter out noisy/spammy events before sending to Sentry."""
    logger_name = event.get("logger", "")

    # Only allow ERROR level from noisy loggers
    for noisy_logger in NOISY_LOGGERS:
        if logger_name.startswith(noisy_logger):
            if event.get("level") not in ("error", "fatal"):
                return None

    return scrub_event(event, hint)


def __setup_logging__():
    global LOGGING_INITED
    if LOGGING_INITED:
        return

    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.arq import ArqIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber
    import sentry_sdk

    sentry_sdk.init(
        dsn=Settings.SENTRY_DSN,
        environment=Settings.ENV,
        integrations=[
            FastApiIntegration(),
            ArqIntegration(),
            LoggingIntegration(
                level=logging.INFO,           # INFO+ logs become breadcrumbs
                event_level=logging.ERROR,    # ERROR+ logs create events
            ),
        ],
        default_integrations=True,
        release=os.getenv("APP_VERSION", "local"),
        event_scrubber=EventScrubber(denylist=DEFAULT_DENYLIST + CUSTOM_DENYLIST),
        send_default_pii=False,
        sample_rate=0.1,
        traces_sample_rate=0.01,
        enable_logs=Settings.IS_SENTRY_LOGGING_ENABLED,
        enable_tracing=Settings.IS_SENTRY_TRACING_ENABLED,
        before_send=_before_send,
        # Secrets inside URL paths (subscription token, bot token): see sentry_scrub.
        before_send_transaction=scrub_event,
        before_breadcrumb=scrub_breadcrumb,
    )
    logging.config.dictConfig(get_logging_config())
    LOGGING_INITED = True
