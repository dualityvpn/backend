from datetime import timedelta
from typing import Dict
import logging
from ..base.scheduler import get_manager
from sdk.event import Observer
from sdk.event import Event
from application.background.get_scheduler import get_scheduler
from sdk.usecase.exception import ApplicationError
from arq import ArqRedis, Retry
from settings import Settings
from adapters.notifications.telegram_adapter import (
    TelegramMessage,
    TelegramNotificationsAdapter,
    TelegramRecipientUnavailable,
)
from sdk.utils import mask_uuid

logger = logging.getLogger("events.ee.SendTelegramEvent")

# Wait between attempts = attempt number x this. After the last attempt the
# message is dropped: a late "your traffic ran out" helps nobody.
RETRY_DEFER_SECONDS = 30
MAX_ATTEMPTS = 4


class SendTelegramEvent(Event[TelegramMessage]):
    """A message to a customer through the customer Telegram bot, sent in the background."""

    name: str = "SendTelegramEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: TelegramMessage,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = TelegramMessage.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError) as e:
            attempt: int = context['job_try']
            if attempt >= MAX_ATTEMPTS:
                logger.warning(
                    "Send telegram event failed for %s (%s), attempt %s of %s, giving up",
                    mask_uuid(event_payload.account), type(e).__name__, attempt, MAX_ATTEMPTS
                )
                return
            defer: int = attempt * RETRY_DEFER_SECONDS
            logger.warning(
                "Send telegram event failed for %s (%s), will retry in %s seconds",
                mask_uuid(event_payload.account), type(e).__name__, defer
            )
            raise Retry(defer=defer)

    @classmethod
    async def raise_background(cls, event_payload: TelegramMessage) -> bool:
        """
        Queue the message.

        Returns:
            True if queued, False if the customer bot is not configured
        """
        if not Settings.TELEGRAM_CUSTOMER_BOT_TOKEN:
            return False
        scheduler: ArqRedis = await get_scheduler()
        await scheduler.enqueue_job(
            "SendTelegramEvent.raise_event",
            event_payload.model_dump(mode="json"),
            _defer_by=timedelta(seconds=1),
        )
        logger.info("Send telegram event raised background for account %s", mask_uuid(event_payload.account))
        return True


class SendTelegramEventObserver(Observer):
    observer_id = "Send Telegram Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: SendTelegramEvent):
        adapter = TelegramNotificationsAdapter(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
        try:
            await adapter.send(event.data)
            logger.info("Telegram message sent for account %s", mask_uuid(event.data.account))
        except TelegramRecipientUnavailable:
            # The user blocked the bot or never started it: nothing to retry.
            logger.info("Telegram message not deliverable for account %s", mask_uuid(event.data.account))
        finally:
            await adapter.close()


def register_send_telegram_event():
    manager = get_manager()
    manager.register(
        events=[SendTelegramEvent],
        handler=SendTelegramEventObserver(),
        is_type_check=True,
    )
