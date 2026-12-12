from uuid import UUID
from typing import Self
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder

from model.vpn.protocols import VPNProtocol
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer
from usecases.storage.shortcuts import get_server_storage, get_region_storage
from usecases.storage.lock import DMELock, Lock

from settings import Settings
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.usecase.exception import ApplicationError

from .request import DestroyVPNServerRequest
from .response import DestroyVPNServerResponse
from usecases.access_control.base import BaseVPNManagementUseCase
from adapters.telegram import get_herald


class DestroyVPNServerUseCase(BaseVPNManagementUseCase):
    """Terraform server destroyed hook"""

    async def __execute__(
        self: Self,
        request: DestroyVPNServerRequest,
    ) -> BaseUseCaseResponse[DestroyVPNServerResponse]:
        if request.access_key != Settings.DISCOVERY_KEY:
            raise ApplicationError(status=403, message='basic is limited')

        dispatch = {
            VPNProtocol.xray_duality: self.destroy_xrayduality,
        }

        if destroy := dispatch.get(request.protocol):
            server: VPNServer = await destroy(request.server_uuid)  # noqa
            await self.mutate_region(server)
            self.logger.info(f'Server destroyed {server.protocol}: {server.uuid}')
            await get_herald().send_server_event(
                f"server destroyed:\n{server.protocol}\n{server.country_code}\n{server.uuid}\nis_bridge:{server.is_bridge}" # noqa
            )

        return BaseUseCaseResponse(DestroyVPNServerResponse())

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

    async def mutate_region(self, server: VPNServer):
        lock: Lock = DMELock.create_lock(
            resource=str(f"region:{server.country_code}"),
            timeout=30,
            blocking=True,
            blocking_timeout=20
        )

        async with lock as _lock:
            assert await _lock.owned()

            region: VPNRegion | None = await self.get_region(server.country_code)
            if not region:
                return
            if server.uuid not in region:
                return
            region.servers.remove(server.uuid)
            region_spec = AndQueryUnit()
            region_spec.add(QueryBuilder({"id": str(region.id)}))
            await get_region_storage().update(region, spec=region_spec)

    async def destroy_xrayduality(self, server_uuid: UUID) -> VPNServer:
        existing: VPNServer | None = await self.get_server(server_id=server_uuid)
        if not existing:
            raise ApplicationError(message=f"Who is: {existing.uuid}")
        existing.is_available = False
        existing.is_deployed = False
        server_spec = AndQueryUnit()
        server_spec.add(QueryBuilder({"uuid": str(server_uuid)}))
        await get_server_storage().update(existing, spec=server_spec)
        return existing
