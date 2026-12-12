from typing import Self
from uuid import UUID
from model.account.account import UserAccount
from model.cache.user import CachedUser
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from interfaces import UserTrafficInterface


class GetUserStatsRequest(BaseUseCaseRequest):
    user_id: UUID


class GetUserStatsResponse(BaseUseCaseResponseData):
    is_suspended: bool
    stats: CachedUser
    limit: int | None


class GetUserStatsUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: GetUserStatsRequest,
    ) -> BaseUseCaseResponse[GetUserStatsResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.user_id), "is_active": True}))
        user: UserAccount | None = await get_user_storage().get_single(spec=spec)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        cached_stats: CachedUser = await CachedUser.get(user.uuid)
        return BaseUseCaseResponse(GetUserStatsResponse(
            stats=cached_stats,
            is_suspended=await traffic_interface.is_suspended(),
            limit=await traffic_interface.current_limit()
        ))
