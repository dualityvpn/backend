from typing import Optional
from arq.worker import ArqRedis
from arq.jobs import Job
from sdk.storage import get_db_gateway
from arq.constants import retry_key_prefix, in_progress_key_prefix, job_key_prefix
from settings import Settings

_SCHEDULER: Optional[ArqRedis] = None


async def get_scheduler() -> ArqRedis:
    global _SCHEDULER

    if _SCHEDULER:
        return _SCHEDULER

    pool = get_db_gateway(**Settings.REDIS_DATABASE)    # same as aioredis.create_redis_pool
    _SCHEDULER = ArqRedis(
        pool_or_conn=pool.connection_pool,
        default_queue_name=Settings.DEFERRED_JOBS_QUEUE_NAME,
        job_serializer=Settings.DEFAULT_BYTE_SERIALIZER,
        job_deserializer=Settings.DEFAULT_BYTE_DESERIALIZER,
    )
    return await get_scheduler()


async def get_job(job_id: str) -> Job:
    return Job(
        job_id=job_id,
        redis=await get_scheduler(),
        _queue_name=Settings.DEFERRED_JOBS_QUEUE_NAME,
        _deserializer=Settings.DEFAULT_BYTE_DESERIALIZER
    )


async def cancel_job(job_id: str):
    pool = get_db_gateway(**Settings.REDIS_DATABASE)
    pipe = pool.pipeline()
    await pipe.delete(
        retry_key_prefix + job_id,
        in_progress_key_prefix + job_id,
        job_key_prefix + job_id
    )
    await pipe.zrem(Settings.DEFERRED_JOBS_QUEUE_NAME, job_id)
    await pipe.execute()
