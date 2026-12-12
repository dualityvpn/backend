import asyncio
from typing import Self
from uuid import UUID
from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter
from model.account.account import UserAccount
from model.cache.user import CachedUser
from model.vpn.access import VPNAUserAccess
from model.vpn.server import VPNServer
from model.vpn.protocols import VPNProtocol
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from usecases.storage.shortcuts import get_vpn_access_storage, get_server_storage
from interfaces import UserTrafficInterface


class ResetUserTrafficUsageRequest(BaseUseCaseRequest):
    user_id: UUID


class ResetUserTrafficUsageResponse(BaseUseCaseResponseData):
    stats: CachedUser


class ResetUserTrafficUsageUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: ResetUserTrafficUsageRequest,
    ) -> BaseUseCaseResponse[ResetUserTrafficUsageResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.user_id), "is_active": True}))
        user: UserAccount | None = await get_user_storage().get_single(spec=spec)
        cached_user: CachedUser = await CachedUser.get(user.uuid)
        if not user:
            raise ApplicationError(status=404, message="User not found")

        access_list: list[VPNAUserAccess] = await self.get_user_access(user_id=user.uuid)
        server_to_access_map: dict[UUID, list[VPNAUserAccess]] = dict()
        for access in access_list:
            if access.server_id in server_to_access_map:
                server_to_access_map[access.server_id].append(access)
                continue
            server_to_access_map[access.server_id] = [access]

        server_tasks = list()
        for server_id, access_list in server_to_access_map.items():
            server_tasks.append(self.reset_traffic(server_id, access_list))
        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        await asyncio.gather(
            *server_tasks,
            traffic_interface.reset_traffic()
        )

        return BaseUseCaseResponse(ResetUserTrafficUsageResponse(stats=cached_user))

    @classmethod
    async def reset_traffic(cls, server_id: UUID, access_list: list[VPNAUserAccess]):
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(server_id)}))
        server: VPNServer = await get_server_storage().get_single(spec=spec)
        adapter: VPNXRAYDualityAdapter = VPNXRAYDualityAdapter(server=server)
        await asyncio.gather(*[adapter.reset_traffic(a) for a in access_list], return_exceptions=True)

    @classmethod
    async def get_user_access(cls, user_id: UUID) -> list[VPNAUserAccess]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user_id)}))
        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"server.protocol": VPNProtocol.xray_duality.value}))
        return await get_vpn_access_storage().list(spec=spec)