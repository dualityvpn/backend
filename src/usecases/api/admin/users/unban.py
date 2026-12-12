from typing import Self
from uuid import UUID
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from model.account.account import UserAccount
from usecases.storage.shortcuts import get_user_storage, set_user_fields
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class UnbanUserRequest(BaseUseCaseRequest):
    user_id: UUID


class UnbanUserResponse(BaseUseCaseResponseData):
    success: bool


class UnbanUserUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: UnbanUserRequest,
    ) -> BaseUseCaseResponse[UnbanUserResponse]:

        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.user_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            assert await _lock.owned()
            spec = AndQueryUnit()
            spec.add(QueryBuilder({"uuid": str(request.user_id), "is_active": True}))
            user: UserAccount | None = await get_user_storage().get_single(spec=spec)
            if not user:
                raise ApplicationError(status=404, message="User not found")
            if not user.is_suspended:
                raise ApplicationError(status=400, message="User is not suspended")
            user.is_suspended = False
            await set_user_fields(user.uuid, {"is_suspended": False}, where={"is_active": True})
            return BaseUseCaseResponse(UnbanUserResponse(success=True))
