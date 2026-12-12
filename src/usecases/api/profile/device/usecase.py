import asyncio
from typing import Self
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account.account import UserDevice
from usecases.api.profile.device.request import AddDeviceIDRequest
from usecases.api.profile.device.response import AddDeviceIDResponse
from usecases.storage.shortcuts import get_user_storage, set_user_fields
from model.account import UserAccount
from sdk.repository.mongo.query_builder import QueryBuilder, QueryUnit
from ..base import BaseProfileUseCase


class AddDeviceIDUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: AddDeviceIDRequest,
    ) -> BaseUseCaseResponse[AddDeviceIDResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            return BaseUseCaseResponse()

        new_device: UserDevice = UserDevice(
            platform=request.platform,
            device_id=request.device_id,
        )
        if not new_device.device_id:
            return BaseUseCaseResponse()

        if new_device in user.devices:
            return BaseUseCaseResponse()
        user.devices.append(new_device)

        existing_devices: list[UserAccount] = await self.find_users_by_device_token(
            device_id=new_device.device_id
        )
        for existing in existing_devices:
            existing.devices.remove(new_device)

        await asyncio.gather(*[self.update_devices(e) for e in existing_devices])
        await self.update_devices(user)

        return BaseUseCaseResponse()

    @classmethod
    async def update_devices(cls, user: UserAccount) -> None:
        await set_user_fields(user.uuid, {"devices": user.serialize()["devices"]})

    @classmethod
    async def find_users_by_device_token(
            cls,
            device_id: str
    ) -> list[UserAccount]:
        q = QueryUnit()
        q.add(QueryBuilder({
            "devices.device_id": device_id
        }))
        return await get_user_storage().list(spec=q)
