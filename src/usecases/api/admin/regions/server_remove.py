from pydantic import Field
from typing import Self
from uuid import UUID
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from usecases.storage.shortcuts import get_region_storage
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class RemoveServerFromRegionRequest(BaseUseCaseRequest):
    region_id: UUID
    server_id: UUID


class RemoveServerFromRegionResponse(BaseUseCaseResponseData):
    success: bool = Field(default=True)


class RemoveServerFromRegionUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: RemoveServerFromRegionRequest,
    ) -> BaseUseCaseResponse[RemoveServerFromRegionResponse]:
        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.region_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            rspec = AndQueryUnit()
            rspec.add(QueryBuilder({"id": str(request.region_id)}))
            region: VPNRegion | None = await get_region_storage().get_single(spec=rspec)
            if not region:
                raise ApplicationError(status=404, message="Region not found")

            sspec = AndQueryUnit()
            sspec.add(QueryBuilder({"uuid": str(request.server_id)}))
            server: VPNServer | None = await get_server_storage().get_single(spec=sspec)
            if not server:
                raise ApplicationError(status=404, message="Server not found")

            if server.uuid not in region.servers:
                raise ApplicationError(status=400, message="Server does not belong to region")

            region.servers.remove(server.uuid)
            await get_region_storage().update(region, rspec)
            return BaseUseCaseResponse(RemoveServerFromRegionResponse())
