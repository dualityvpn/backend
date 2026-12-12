import asyncio
from uuid import UUID
from typing import Self
from datetime import datetime

from sdk.usecase.use_case import BaseUseCaseResponse
from model.cache.user import CachedUser
from model.cache.limits import UserLimit

from .request import GetLimitsRequest
from .response import GetLimitsResponse, TrafficInfo

from usecases.api.profile.base import BaseProfileUseCase
from interfaces import UserTrafficInterface


class GetLimitsUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: GetLimitsRequest,
    ) -> BaseUseCaseResponse[GetLimitsResponse]:
        user_id: UUID = request.token.user_id
        user, cache, limit = await asyncio.gather(*[
            self.find_user(user_id),
            CachedUser.get(user_id),
            UserLimit.get(user_id)
        ])
        next_reset: datetime | None = await cache.get_next_reset(user.uuid)
        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        return BaseUseCaseResponse(GetLimitsResponse(
            limits=self.get_traffic_info(cache, limit, next_reset),
            is_online=bool(cache.is_online),
            is_suspended=await traffic_interface.is_suspended() or user.is_suspended
        ))

    @classmethod
    def get_traffic_info(
            cls,
            cache: CachedUser,
            limit: UserLimit | None,
            next_reset: datetime | None
    ) -> TrafficInfo:
        current_usage = cache.traffic_data.uplink + cache.traffic_data.downlink
        if limit is not None and current_usage >= limit.limit:
            current_usage = limit.limit
        return TrafficInfo(
            max_usage=limit.limit if limit else None,
            current_usage=current_usage,
            next_reset=cls._shift_datetime(next_reset)
        )
