from typing import Self

from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.usecase.exception import ApplicationError
from model.account import UserAccount
from model.vpn.server import VPNServer

from .request import VPNAvailabilityRequest
from .response import VPNAvailabilityResponse, VPNAvailableServerResponse
from ..base import BaseVPNUseCase
from ..exceptions import BaseVPNAvailabilityException
from usecases.storage.shortcuts import get_server_storage

from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder


class VPNAvailableServersUseCase(BaseVPNUseCase):

    IS_TOGGLED_OFF: bool = True

    async def __execute__(
        self: Self,
        request: VPNAvailabilityRequest,
    ) -> BaseUseCaseResponse[VPNAvailabilityResponse]:
        if self.IS_TOGGLED_OFF:
            raise ApplicationError(message="Please update your app.")

        user: UserAccount | None = await self.find_user_by_user_id(request.token.user_id)
        if not user:
            raise BaseVPNAvailabilityException(status=400, message="Invalid session")
        self.logger.info("VPN Availability requested")
        servers: list[VPNServer] = await self.get_available_servers()

        servers_response: list[VPNAvailableServerResponse] = [self.server_response(s) for s in servers]
        return BaseUseCaseResponse(VPNAvailabilityResponse(servers_response))

    @classmethod
    async def get_available_servers(cls) -> list[VPNServer]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"is_available": True, "is_deployed": True}))
        return await get_server_storage().list(spec=q)

    @classmethod
    def server_response(cls, server: VPNServer) -> VPNAvailableServerResponse:
        location: str = server.server.host_name.split("-")[0]

        return VPNAvailableServerResponse(
            id=server.uuid,
            ip_address=server.server.address,
            country_code=server.country_code,
            # host_name: "<city>-<address>"
            location=location,
            is_premium=server.is_premium
        )
