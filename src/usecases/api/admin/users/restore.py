from typing import Self
from uuid import UUID
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from model.account.account import UserAccount
from usecases.storage.shortcuts import get_user_storage, set_user_fields
from usecases.api.auth.base import BaseAuthUseCase
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class RestoreUserRequest(BaseUseCaseRequest):
    user_id: UUID


class RestoreUserResponse(BaseUseCaseResponseData):
    user_id: UUID
    email: str
    is_active: bool
    is_suspended: bool


class RestoreUserUseCase(BaseUseCase):
    """
    Bring back an account deleted by its owner (deactivated).

    The password is kept by a deletion, so the account logs in with it again.
    The subscription token is issued anew on the first request for it.
    The Firebase link is not restored: the user signs in with Firebase again to link it.
    """

    async def __execute__(
            self: Self,
            request: RestoreUserRequest,
    ) -> BaseUseCaseResponse[RestoreUserResponse]:

        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.user_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            spec = AndQueryUnit()
            spec.add(QueryBuilder({"uuid": str(request.user_id)}))
            user: UserAccount | None = await get_user_storage().get_single(spec=spec)
            if not user:
                raise ApplicationError(status=404, message="User not found")
            if user.is_active:
                raise ApplicationError(status=400, message="User is active")
            if await BaseAuthUseCase.find_user_by_email(user.email):
                raise ApplicationError(status=409, message="Another active account uses this email")
            user.is_active = True
            await set_user_fields(user.uuid, {"is_active": True}, where={"is_active": False})

            self.logger.info("user restored", extra={"user_id": str(request.user_id)})

            return BaseUseCaseResponse(RestoreUserResponse(
                user_id=user.uuid,
                email=user.email,
                is_active=user.is_active,
                is_suspended=user.is_suspended,
            ))
