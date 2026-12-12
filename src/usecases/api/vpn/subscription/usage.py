import asyncio
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from model.cache.limits import UserLimit
from model.cache.user import CachedUser
from usecases.api.profile.limits.usecase import GetLimitsUseCase


@dataclass
class TrafficUsage:
    used: int                    # bytes, never more than the limit
    limit: int | None            # bytes; None = unlimited
    next_reset: datetime | None


async def traffic_usage(user_id: UUID) -> TrafficUsage:
    """
    The account's traffic numbers, exactly as ``GET /v1/profile/limits`` computes
    them (``GetLimitsUseCase.get_traffic_info``): the one source for the
    subscription headers and the subscription info endpoint.
    """
    cache, limit = await asyncio.gather(CachedUser.get(user_id), UserLimit.get(user_id))
    info = GetLimitsUseCase.get_traffic_info(cache, limit, await cache.get_next_reset(user_id))
    return TrafficUsage(used=info.current_usage, limit=info.max_usage, next_reset=info.next_reset)
