from typing import Self
from uuid import UUID
from model.account.account import UserAccount
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from interfaces import UserTrafficInterface


class RemoveUserLimitsRequest(BaseUseCaseRequest):
    user_id: UUID


class RemoveUserLimitsResponse(BaseUseCaseResponseData):
    is_suspended: bool


class RemoveUserLimitsUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: RemoveUserLimitsRequest,
    ) -> BaseUseCaseResponse[RemoveUserLimitsResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.user_id), "is_active": True}))
        user: UserAccount | None = await get_user_storage().get_single(spec=spec)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        traffic_interface = UserTrafficInterface(user_id=user.uuid)
        await traffic_interface.set_unlimited()
        return BaseUseCaseResponse(RemoveUserLimitsResponse(
            is_suspended=await traffic_interface.is_suspended(),
        ))
