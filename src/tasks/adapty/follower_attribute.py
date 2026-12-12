from datetime import datetime, timedelta
from typing import Dict
from uuid import UUID
import logging
from pydantic import BaseModel
from ..base.retry import RetryPolicy
from ..base.scheduler import get_manager
from sdk.event import Observer
from sdk.event import Event
from application.background.get_scheduler import get_scheduler
from adapters.telegram.alert import alert
from sdk.usecase.exception import ApplicationError
from arq import ArqRedis, Retry

logger = logging.getLogger("events.ee.SyncFollowerAttributeEvent")

# The retries of the Adapty profile job: 1, 2 and 3 minutes apart, four attempts.
RETRY = RetryPolicy(max_attempts=4, defer_seconds=60)


class SyncFollowerAttributePayload(BaseModel):
    user_id: UUID


class SyncFollowerAttributeEvent(Event[SyncFollowerAttributePayload]):
    """Write an account's follower discount to its Adapty profile in the background, with retries."""

    name: str = "SyncFollowerAttributeEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: SyncFollowerAttributePayload,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = SyncFollowerAttributePayload.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError) as e:
            attempt: int = context['job_try']
            reason = f"{type(e).__name__}, status={getattr(e, 'status', None)}"
            defer: int | None = RETRY.defer_after(attempt)
            if defer is None:
                await alert(logger, "FOLLOWER_ATTRIBUTE_NOT_WRITTEN", f"attempt {attempt} of {RETRY.max_attempts}",
                            reason=reason, user_id=event_payload.user_id)
                return
            logger.warning(
                "follower attribute: attempt %s of %s failed (%s), will retry in %s seconds: user_id=%s",
                attempt, RETRY.max_attempts, reason, defer, event_payload.user_id
            )
            raise Retry(defer=defer)

    @classmethod
    async def raise_background(cls, user_id: UUID, at: datetime | None = None):
        """
        Queue a run for the account: now, or at ``at``. A run at a moment has one job per account and moment, so the
        end of one window is queued once however often the attribute is set; a run now is never merged (an earlier
        one may have read an older state).
        """
        scheduler: ArqRedis = await get_scheduler()
        payload = SyncFollowerAttributePayload(user_id=user_id).model_dump(mode="json")
        if at is None:
            await scheduler.enqueue_job("SyncFollowerAttributeEvent.raise_event", payload,
                                        _defer_by=timedelta(seconds=1))
        else:
            await scheduler.enqueue_job("SyncFollowerAttributeEvent.raise_event", payload, _defer_until=at,
                                        _job_id=f"follower-attribute:{user_id}:{int(at.timestamp())}")
        logger.info("follower attribute: scheduled at %s: user_id=%s", at or "once", user_id)


class SyncFollowerAttributeEventObserver(Observer):
    observer_id = "Sync Follower Attribute Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: SyncFollowerAttributeEvent):
        from usecases.api.partner.follower_attribute import (SyncFollowerAttributeRequest,
                                                             SyncFollowerAttributeUseCase, follower_attribute_enabled)
        if not follower_attribute_enabled():
            logger.warning("follower attribute: SKIPPED, ADAPTY_SECRET_KEY is empty in the worker: user_id=%s",
                           event.data.user_id)
            return
        response = await SyncFollowerAttributeUseCase(recheck=SyncFollowerAttributeEvent.raise_background).execute(
            SyncFollowerAttributeRequest(user_id=event.data.user_id))
        response.raise_for_first_error()


def register_sync_follower_attribute_event():
    manager = get_manager()
    manager.register(
        events=[SyncFollowerAttributeEvent],
        handler=SyncFollowerAttributeEventObserver(),
        is_type_check=True,
    )
