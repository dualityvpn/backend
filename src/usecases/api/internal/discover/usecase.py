from uuid import uuid4, UUID
from typing import Self
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder

from model.vpn.protocols import VPNProtocol
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer, VPNShadowSocksOutlineManagement
from usecases.storage.shortcuts import get_server_storage, get_region_storage

from settings import Settings
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.usecase.exception import ApplicationError

from .request import (
    DiscoverVPNServerRequest,
    DiscoverVPNOutlineRequest,
    DiscoverVPNDualityXrayRequest
)
from .response import DiscoverVPNServerResponse
from usecases.access_control.base import BaseVPNManagementUseCase
from adapters.telegram import get_herald


class DiscoverVPNServerUseCase(BaseVPNManagementUseCase):
    """Adding server to DB, making it accessible to users"""

    async def __execute__(
        self: Self,
        request: DiscoverVPNServerRequest,
    ) -> BaseUseCaseResponse[DiscoverVPNServerResponse]:
        if request.access_key != Settings.DISCOVERY_KEY:
            raise ApplicationError(status=403, message='basic is limited')

        dispatch = {
            VPNProtocol.outline: self.acknowledge_outline,
            VPNProtocol.xray_duality: self.acknowledge_xrayduality,
        }

        if register := dispatch.get(request.protocol):
            server: VPNServer = register(request.discovery_request)
            self.logger.info(f'Server discovered {request.protocol}: {server.uuid}')
            await self.check_and_register(server)
            await get_herald().send_server_event(
                f"server discovered:"
                f"\nbridge: {server.is_bridge}"
                f"\npremium: {server.is_premium}"
                f"\n{request.protocol}"
                f"\n{server.country_code}"
                f"\n{server.uuid}"
            )

        return BaseUseCaseResponse(DiscoverVPNServerResponse())

    @classmethod
    async def get_server(cls, server_id: UUID) -> VPNServer | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(server_id)}))
        return await get_server_storage().get_single(spec=q)

    @classmethod
    async def get_region(cls, region: str) -> VPNRegion:
        q = AndQueryUnit()
        q.add(QueryBuilder({"country_code": region}))
        return await get_region_storage().get_single(spec=q)

    async def check_and_register(self, server: VPNServer):
        existing: VPNServer | None = await self.get_server(server_id=server.uuid)
        if existing:
            raise ApplicationError(message=f"Already exists: {existing.uuid}")

        region: VPNRegion | None = await self.get_region(server.country_code)
        if not region:
            raise ApplicationError(message=f"Unsupported region: {server.country_code}")

        if not server.is_bridge:
            region.servers.append(server.uuid)
            region_spec = AndQueryUnit()
            region_spec.add(QueryBuilder({"id": str(region.id)}))
            await get_region_storage().update(region, spec=region_spec)
        await get_server_storage().create(item=server)

    @staticmethod
    def acknowledge_xrayduality(request: DiscoverVPNDualityXrayRequest) -> VPNServer:
        server = VPNServer(**request.model_dump(mode='json'))
        server.is_deployed = True
        return server

    @staticmethod
    def acknowledge_outline(request: DiscoverVPNOutlineRequest) -> VPNServer:
        server = VPNServer(
            uuid=uuid4(),
            protocol=VPNProtocol.outline,
            server=VPNShadowSocksOutlineManagement(
                api_key=request.api_key,
                api_port=request.api_port,
                api_page=request.api_page,
                host_name=request.host_name,
                address=request.address,
                keys_port=request.keys_port
            )
        )
        server.is_available = True
        server.is_deployed = True
        return server
