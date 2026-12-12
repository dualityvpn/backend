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
from adapters.notifications.email_adapter import EmailMessage, MailAdapter
from model.account.account import is_deliverable_email

logger = logging.getLogger("events.ee.SendEmailEvent")


def deliverable(message: EmailMessage) -> bool:
    """True when the message has recipients and every one of them is a real address."""
    recipients = message.recipients or []
    return bool(recipients) and all(is_deliverable_email(r.email) for r in recipients)


class SendEmailEvent(Event[EmailMessage]):

    name: str = "SendEmailEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: EmailMessage,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = EmailMessage.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError):
            retry_defer: int = 10
            logger.exception(
                "Send email event failed, will retry in %s seconds",
                context['job_try'] * retry_defer
            )
            raise Retry(defer=context['job_try'] * retry_defer)

    @classmethod
    async def raise_background(cls, event_payload: EmailMessage):
        # The one place every email leaves from. An account registered through
        # Telegram has a placeholder address: nothing is ever sent to it.
        if not deliverable(event_payload):
            logger.info("Send email event dropped: recipient has no deliverable address")
            return
        scheduler: ArqRedis = await get_scheduler()
        await scheduler.enqueue_job(
            "SendEmailEvent.raise_event",
            event_payload.model_dump(mode="json"),
            _defer_by=timedelta(seconds=1),
        )
        logger.info("Send email event raised background")


class SendEmailEventObserver(Observer):
    observer_id = "Send Email Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: SendEmailEvent):
        if not deliverable(event.data):
            return
        await MailAdapter(Settings().MAILERSEND_API_KEY).send(event.data)
        logger.info("Send email event handled successfully in background")


def register_send_mail_event():
    manager = get_manager()
    manager.register(
        events=[SendEmailEvent],
        handler=SendEmailEventObserver(),
        is_type_check=True,
    )
