from uuid import UUID
from sdk.usecase.response import BaseUseCaseResponseRootData, BaseUseCaseResponseData


class VPNAvailableRegionResponse(BaseUseCaseResponseData):
    id: UUID
    country_code: str
    is_premium: bool


class VPNAvailabilityV2Response(BaseUseCaseResponseRootData[list[VPNAvailableRegionResponse]]):
    pass
