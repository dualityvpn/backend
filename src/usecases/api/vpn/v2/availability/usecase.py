from typing import Self

from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount
from model.vpn.region import VPNRegion

from .request import VPNAvailabilityV2Request
from .response import VPNAvailabilityV2Response, VPNAvailableRegionResponse
from ...base import BaseVPNUseCase
from ...exceptions import BaseVPNAvailabilityException
from usecases.storage.shortcuts import get_region_storage

from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder


class VPNAvailableServersV2UseCase(BaseVPNUseCase):

    async def __execute__(
        self: Self,
        request: VPNAvailabilityV2Request,
    ) -> BaseUseCaseResponse[VPNAvailabilityV2Response]:
        user: UserAccount | None = await self.find_user_by_user_id(request.token.user_id)
        if not user:
            raise BaseVPNAvailabilityException(status=400, message="Invalid session")
        regions: list[VPNRegion] = await self.get_available_regions()

        regions: list[VPNAvailableRegionResponse] = [self.region_response(s) for s in regions]
        regions: list[VPNAvailableRegionResponse] = sorted(regions, key=lambda r: r.is_premium)
        return BaseUseCaseResponse(VPNAvailabilityV2Response(regions))

    @classmethod
    async def get_available_regions(cls) -> list[VPNRegion]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"is_available": True, "servers": {"$ne": []}}))
        return await get_region_storage().list(spec=q)

    @classmethod
    def region_response(cls, region: VPNRegion) -> VPNAvailableRegionResponse:
        return VPNAvailableRegionResponse(
            id=region.id,
            country_code=region.country_code,
            is_premium=region.is_premium,
        )
