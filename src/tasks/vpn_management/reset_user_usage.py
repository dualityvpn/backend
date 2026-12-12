from uuid import UUID
from pydantic import BaseModel
from datetime import timedelta
from typing import Dict
import logging
from ..base.scheduler import get_manager
from sdk.event import Observer
from sdk.event import Event
from application.background.get_scheduler import get_scheduler, cancel_job, get_job
from sdk.usecase.exception import ApplicationError
from arq import ArqRedis, Retry
from arq.jobs import Job, JobStatus
from adapters.telegram import get_herald

logger = logging.getLogger("events.ee.ResetUsageEvent")


def format_timedelta(delta: timedelta) -> str:
    days = delta.days
    hours, remainder = divmod(delta.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    readable = f"{days}d. {hours}h. {minutes}m. {seconds}s."
    return readable


class ResetUsageEventPayload(BaseModel):
    user_id: UUID
    recurrent: timedelta | None = None


class ResetUsageEvent(Event[ResetUsageEventPayload]):

    name: str = "ResetUsageEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: ResetUsageEventPayload,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = ResetUsageEventPayload.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError):
            retry_defer: int = 10
            raise Retry(defer=context['job_try'] * retry_defer)

    @classmethod
    async def raise_background(cls, event_payload: ResetUsageEventPayload, defer_by: timedelta):
        scheduler: ArqRedis = await get_scheduler()
        job_id: str = f"limit-watchdog:{str(event_payload.user_id)}"
        cancelled: bool = await cancel_job(job_id)
        await scheduler.enqueue_job(
            "ResetUsageEvent.raise_event",
            event_payload.model_dump(mode="json"),
            _defer_by=defer_by,
            _job_id=job_id
        )
        await get_herald().send_server_event(
            f"limits: release watchdog set ETA: {format_timedelta(defer_by)}\n"
            f"schedule overriden: {cancelled}\n",
            f"{event_payload.user_id}"
        )


class ResetUsageEventObserver(Observer):
    observer_id = "Reset usage event observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: ResetUsageEvent):
        from interfaces import UserTrafficInterface
        interface = UserTrafficInterface(user_id=event.data.user_id)
        await get_herald().send_server_event(
            f"limits: release watchdog triggered\n"
            f"user: {event.data.user_id}\n"
        )
        await interface.process_scheduled_reset()


def register_reset_usage_event():
    manager = get_manager()
    manager.register(
        events=[ResetUsageEvent],
        handler=ResetUsageEventObserver(),
        is_type_check=True,
    )
