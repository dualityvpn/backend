from typing import Self
from model.vpn.region import VPNRegion
from usecases.storage.shortcuts import get_region_storage
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse


class ListRegionsRequest(BaseUseCaseRequest):
    pass


class ListRegionsResponse(BaseUseCaseResponseData):
    regions: list[VPNRegion]


class ListRegionsUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: ListRegionsRequest,
    ) -> BaseUseCaseResponse[ListRegionsResponse]:
        regions: list[VPNRegion] = await get_region_storage().list()
        return BaseUseCaseResponse(ListRegionsResponse(
            regions=regions
        ))
