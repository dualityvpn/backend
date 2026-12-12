from pydantic import Field
from typing import Self
from uuid import UUID
from model.account.account import UserAccount
from model.cache.user import CachedUser
from model.repr.data import MB, GB
from model.traffic.package import DataPackage
from model.traffic.catalogue import custom_package
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from interfaces import UserTrafficInterface


class AddTrafficUserRequest(BaseUseCaseRequest):
    user_id: UUID
    gigabytes: int = Field(description="Gigabytes to add to limit")
    megabytes: int = Field(description="Megabytes to add to limit")


class AddTrafficUserResponse(BaseUseCaseResponseData):
    is_suspended: bool
    stats: CachedUser
    limit: int | None


class AddTrafficUserUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: AddTrafficUserRequest,
    ) -> BaseUseCaseResponse[AddTrafficUserResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.user_id), "is_active": True}))
        user: UserAccount | None = await get_user_storage().get_single(spec=spec)
        if not user:
            raise ApplicationError(status=404, message="User not found")

        package_size: int = request.gigabytes * GB + request.megabytes * MB
        if 10 * MB > package_size > 10 * GB:
            raise ApplicationError(message="Min size: 10MB, max size: 10GB", status=400)

        user_cache: CachedUser = await CachedUser.get(user.uuid)
        limit_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)

        package: DataPackage = custom_package(size=package_size)
        new_limit: int = await limit_interface.extend_limit(package)
        return BaseUseCaseResponse(AddTrafficUserResponse(
            stats=user_cache,
            is_suspended=await limit_interface.is_suspended(),
            limit=new_limit
        ))
