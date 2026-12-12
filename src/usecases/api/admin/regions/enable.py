from pydantic import Field
from typing import Self
from uuid import UUID
from model.vpn.region import VPNRegion
from usecases.storage.shortcuts import get_region_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class EnableRegionRequest(BaseUseCaseRequest):
    region_id: UUID


class EnableRegionResponse(BaseUseCaseResponseData):
    success: bool = Field(default=True)


class EnableRegionUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: EnableRegionRequest,
    ) -> BaseUseCaseResponse[EnableRegionResponse]:

        spec = AndQueryUnit()
        spec.add(QueryBuilder({"id": str(request.region_id)}))
        region: VPNRegion | None = await get_region_storage().get_single(spec=spec)
        if not region:
            raise ApplicationError(status=404, message="Region not found")
        if region.is_available:
            raise ApplicationError(status=400, message="Region already enabled")
        region.is_available = True
        await get_region_storage().update(region, spec)
        return BaseUseCaseResponse(EnableRegionResponse())
