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
from adapters.notifications.apple_adapter import AppleNotificationsAdapter
from adapters.notifications.android_adapter import AndroidNotificationsAdapter
from adapters.notifications.models import PushNotification, DevicePlatform
from sdk.utils import mask_uuid

logger = logging.getLogger("events.ee.SendPushEvent")


class SendPushEvent(Event[PushNotification]):

    name: str = "SendPushEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: PushNotification,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = PushNotification.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError):
            retry_defer: int = 10
            logger.exception(
                "Send push event failed for %s, will retry in %s",
                mask_uuid(event_payload.account),
                context['job_try'] * retry_defer
            )
            raise Retry(defer=context['job_try'] * retry_defer)

    @classmethod
    async def raise_background(cls, event_payload: PushNotification):
        scheduler: ArqRedis = await get_scheduler()
        await scheduler.enqueue_job(
            "SendPushEvent.raise_event",
            event_payload.model_dump(mode="json"),
            _defer_by=timedelta(seconds=1),
        )
        logger.info("Send push event raised background for account %s", mask_uuid(event_payload.account))


class SendPushEventObserver(Observer):
    observer_id = "Send Push Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: SendPushEvent):
        try:
            if event.data.platform == DevicePlatform.IOS:
                apns = AppleNotificationsAdapter(**Settings.APNS)
                await apns.send(event.data)
                logger.info(
                    "iOS push event handled successfully for account %s", mask_uuid(event.data.account)
                )
            elif event.data.platform == DevicePlatform.ANDROID:
                android_adapter = AndroidNotificationsAdapter()
                await android_adapter.send(event.data)
                logger.info(
                    "Android push event handled successfully for account %s", mask_uuid(event.data.account)
                )
            else:
                logger.error("Unknown platform: %s for account %s", event.data.platform, mask_uuid(event.data.account))
                raise ApplicationError(message="Unsupported platform", status=400)
        except Exception as e:
            logger.error("Failed to send push notification for account %s: %s", mask_uuid(event.data.account), str(e))
            raise


def register_send_push_event():
    manager = get_manager()
    manager.register(
        events=[SendPushEvent],
        handler=SendPushEventObserver(),
        is_type_check=True,
    )
