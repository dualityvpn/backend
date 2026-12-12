from pydantic import Field
from typing import Self
from uuid import UUID
from model.vpn.region import VPNRegion
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from usecases.storage.shortcuts import get_region_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class DisableRegionRequest(BaseUseCaseRequest):
    region_id: UUID


class DisableRegionResponse(BaseUseCaseResponseData):
    success: bool = Field(default=True)


class DisableRegionUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: DisableRegionRequest,
    ) -> BaseUseCaseResponse[DisableRegionResponse]:
        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.region_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            spec = AndQueryUnit()
            spec.add(QueryBuilder({"id": str(request.region_id)}))
            region: VPNRegion | None = await get_region_storage().get_single(spec=spec)
            if not region:
                raise ApplicationError(status=404, message="Region not found")
            if not region.is_available:
                raise ApplicationError(status=400, message="Region already disabled")
            region.is_available = False
            await get_region_storage().update(region, spec)
            # TODO Revoke access
            return BaseUseCaseResponse(DisableRegionResponse())
