import logging
from typing import Protocol, Optional, Dict
from arq.worker import Worker, RedisSettings, get_kwargs, Function
from settings import Settings
from tasks.base.scheduler import get_manager
from tasks.base.register import register_event_observers
from sdk.storage.redis.connection_string import RedisConnectionString

from tasks.notifications.send_mail import SendEmailEvent
from tasks.notifications.send_push import SendPushEvent
from tasks.notifications.send_telegram import SendTelegramEvent
from tasks.vpn_management.acknowledge import AcknowledgeDiscoveredServerEvent
from tasks.vpn_management.reset_user_usage import ResetUsageEvent
from tasks.adapty.ensure_profile import EnsureAdaptyProfileEvent
from tasks.adapty.follower_attribute import SyncFollowerAttributeEvent


class DeferredJobsWorker(Worker):

    async def stop(self):
        await self.close()


def resolve_redis_settings() -> RedisSettings:
    _conn_string = RedisConnectionString(**Settings().REDIS_DATABASE)
    if not _conn_string.is_tls:
        return RedisSettings(
            username=_conn_string.user,
            host=_conn_string.host,
            port=_conn_string.port,
            database=int(_conn_string.db),
            password=_conn_string.password,
            conn_retries=10,
            conn_retry_delay=5,
            ssl=_conn_string.use_ssl,
            ssl_cert_reqs=None if not _conn_string.use_ssl else "required"
        )
    return RedisSettings(
        username=_conn_string.user,
        host=_conn_string.host,
        port=_conn_string.port,
        database=int(_conn_string.db),
        password=_conn_string.password,
        ssl=True,
        ssl_cert_reqs="required",
        ssl_ca_certs=_conn_string.absolute_cert_path(),
        conn_retries=10,
        conn_retry_delay=5
    )


def generate_cron_args(interval_seconds: int):
    # get rid of this shit
    if interval_seconds < 1 or interval_seconds > 86400:
        raise ValueError("1 sec to 1 day interval supported")

    cron_args = {}

    if interval_seconds % 3600 == 0:
        step = interval_seconds // 3600
        cron_args["hour"] = set(range(0, 24, step))
    if interval_seconds % 60 == 0:
        step = interval_seconds // 60
        cron_args["minute"] = set(range(0, 60, step))
    else:
        cron_args["second"] = set(range(0, 60, interval_seconds))

    return cron_args


class WorkerSettings(Protocol):

    redis_settings = resolve_redis_settings()

    functions = [
        # Internal
        SendEmailEvent.raise_event,
        SendPushEvent.raise_event,
        SendTelegramEvent.raise_event,
        AcknowledgeDiscoveredServerEvent.raise_event,
        EnsureAdaptyProfileEvent.raise_event,
        SyncFollowerAttributeEvent.raise_event,

        Function(
            coroutine=ResetUsageEvent.raise_event,  # noqa
            keep_result_s=0,
            keep_result_forever=False,
            # Overriding max retries
            max_tries=5,
            name="ResetUsageEvent.raise_event",
            # Overriding default job timeout
            timeout_s=60 * 60 * 24
        ),
    ]

    max_tries = 10
    pol_delay = 0.2
    max_jobs = 50
    allow_abort_jobs = True

    health_check_interval = 10
    health_check_key = Settings.DEFERRED_JOBS_HEALTHCHECK_NAME

    queue_name = Settings.DEFERRED_JOBS_QUEUE_NAME

    # time to wait before cancelling tasks after a signal.
    # Useful together with terminationGracePeriodSeconds in kubernetes,
    # when you want to make the pod complete jobs before shutting down.
    # The worker will not pick new tasks while waiting for shut down.
    # NB: Kubernetes' default terminationGracePeriodSeconds is 30 seconds
    job_completion_wait = 20

    handle_signals = True

    job_serializer = Settings.DEFAULT_BYTE_SERIALIZER
    job_deserializer = Settings.DEFAULT_BYTE_DESERIALIZER

    async def startup(ctx: Dict):     # noqa
        from application.setup.logging import __setup_logging__
        __setup_logging__()
        from application.setup.catalog import require_catalog
        require_catalog()
        ctx["logger"] = logging.getLogger("ARQWorker")
        ctx["event_manager"] = get_manager()
        register_event_observers()

    async def shutdown(ctx):               # noqa
        # Close Telegram herald's aiohttp session to prevent "Unclosed connector" errors
        from adapters.telegram import get_herald
        try:
            await get_herald().close()
        except Exception as e:
            ctx.get("logger", logging).warning(f"Error closing herald session: {e}")

    async def on_job_start(ctx):    # noqa
        pass

    async def on_job_end(ctx):     # noqa
        pass

    async def after_job_end(ctx):   # noqa
        pass

    on_startup = startup
    on_shutdown = shutdown


_WORKER: Optional[DeferredJobsWorker] = None


def get_worker() -> DeferredJobsWorker:
    global _WORKER
    if _WORKER:
        return _WORKER
    _WORKER = DeferredJobsWorker(**{**get_kwargs(WorkerSettings)})    # noqa
    return get_worker()