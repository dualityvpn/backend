from datetime import timedelta
from typing import Dict
from uuid import UUID
import logging
from pydantic import BaseModel
from ..base.retry import RetryPolicy
from ..base.scheduler import get_manager
from sdk.event import Observer
from sdk.event import Event
from application.background.get_scheduler import get_scheduler
from sdk.usecase.exception import ApplicationError
from arq import ArqRedis, Retry

logger = logging.getLogger("events.ee.EnsureAdaptyProfileEvent")

# Wait between attempts = attempt number x this: 1, 2 and 3 minutes, four attempts
# over about six minutes. After the last one the job gives up (it does not use the
# worker's max_tries of 10).
RETRY_DEFER_SECONDS = 60
MAX_ATTEMPTS = 4
RETRY = RetryPolicy(max_attempts=MAX_ATTEMPTS, defer_seconds=RETRY_DEFER_SECONDS)


class EnsureAdaptyProfilePayload(BaseModel):
    user_id: UUID


class EnsureAdaptyProfileEvent(Event[EnsureAdaptyProfilePayload]):
    """Create the Adapty profile of an account in the background, with retries."""

    name: str = "EnsureAdaptyProfileEvent"
    is_internal: bool = True

    def __init__(
            self,
            data: EnsureAdaptyProfilePayload,
            **kwargs
    ):
        super().__init__(data=data, **kwargs)

    @classmethod
    async def raise_event(cls, context: Dict, data: Dict):
        event_payload = EnsureAdaptyProfilePayload.model_validate(data)
        try:
            await get_manager().raise_event(
                cls(data=event_payload)
            )
        except (Exception, ApplicationError) as e:
            # One WARNING line per failed attempt; the Adapty client logs nothing
            # for the profile calls.
            attempt: int = context['job_try']
            reason = f"{type(e).__name__}, status={getattr(e, 'status', None)}"
            defer: int | None = RETRY.defer_after(attempt)
            if defer is None:
                logger.warning(
                    "adapty profile: attempt %s of %s failed (%s), giving up, left to the backfill: user_id=%s",
                    attempt, MAX_ATTEMPTS, reason, event_payload.user_id
                )
                return
            logger.warning(
                "adapty profile: attempt %s of %s failed (%s), will retry in %s seconds: user_id=%s",
                attempt, MAX_ATTEMPTS, reason, defer, event_payload.user_id
            )
            raise Retry(defer=defer)

    @classmethod
    async def raise_background(cls, event_payload: EnsureAdaptyProfilePayload):
        scheduler: ArqRedis = await get_scheduler()
        await scheduler.enqueue_job(
            "EnsureAdaptyProfileEvent.raise_event",
            event_payload.model_dump(mode="json"),
            _defer_by=timedelta(seconds=1),
            # One pending job per account: a repeated request is a no-op.
            _job_id=f"adapty-profile:{event_payload.user_id}",
        )
        logger.info("adapty profile: scheduled: user_id=%s", event_payload.user_id)


class EnsureAdaptyProfileEventObserver(Observer):
    observer_id = "Ensure Adapty Profile Event Observer"

    def __init__(self):
        super().__init__()

    async def handle_event(self, event: EnsureAdaptyProfileEvent):
        from usecases.api.subscription.adapty_profile import ensure_adapty_profile
        if not await ensure_adapty_profile(event.data.user_id):
            # The job exists, so the web process has the feature on. Finishing
            # quietly here would look like a created profile.
            logger.warning(
                "adapty profile: SKIPPED, no profile created: the worker has the feature off "
                "(ADAPTY_PROFILE_SYNC_ENABLED is not true or ADAPTY_SECRET_KEY is empty in this "
                "process) while the web process scheduled the job: user_id=%s",
                event.data.user_id
            )


def register_ensure_adapty_profile_event():
    manager = get_manager()
    manager.register(
        events=[EnsureAdaptyProfileEvent],
        handler=EnsureAdaptyProfileEventObserver(),
        is_type_check=True,
    )
