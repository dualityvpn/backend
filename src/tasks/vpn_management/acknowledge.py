from uuid import UUID
from datetime import timedelta
from typing import Dict
import logging
from ..base.scheduler import get_manager
from sdk.event import Observer
from sdk.event import Event
from application.background.get_scheduler import get_scheduler
from sdk.usecase.exception import ApplicationError
from arq import ArqRedis, Retry


logger = logging.getLogger("events.ee.AcknowledgeDiscoveredServerEvent")


class AcknowledgeDiscoveredServerEvent(Event[UUID]):

    name: str = "AcknowledgeDiscoveredServerEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: UUID,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: str):
        data = UUID(data)
        try:
            await get_manager().raise_event(
                cls(data=data)
            )
        except (Exception, ApplicationError):
            retry_defer: int = 10
            logger.exception(
                f"Failed to acknowledge discovered server "
                f"will retry in {context['job_try']*retry_defer}"
            )
            raise Retry(defer=context['job_try'] * retry_defer)

    @classmethod
    async def raise_background(cls, event_payload: UUID):
        scheduler: ArqRedis = await get_scheduler()
        await scheduler.enqueue_job(
            "AcknowledgeDiscoveredServerEvent.raise_event",
            str(event_payload),
            _defer_by=timedelta(seconds=1),
        )
        logger.info(f"Discovered vpn server acknowledged: {event_payload}")


class AcknowledgeDiscoveredServerObserver(Observer):
    observer_id = "Send Email Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: AcknowledgeDiscoveredServerEvent):
        logger.info(
            f"Acknowledge discovered server event handled successfully in background for {event.data}"
        )


def register_acknowledge_discovered_server_event():
    manager = get_manager()
    manager.register(
        events=[AcknowledgeDiscoveredServerEvent],
        handler=AcknowledgeDiscoveredServerObserver(),
        is_type_check=True,
    )
