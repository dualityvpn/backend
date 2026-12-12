from uuid import UUID
from pydantic import IPvAnyAddress
from sdk.usecase.response import BaseUseCaseResponseRootData, BaseUseCaseResponseData


class VPNAvailableServerResponse(BaseUseCaseResponseData):
    id: UUID
    location: str
    ip_address: IPvAnyAddress
    country_code: str
    is_premium: bool


class VPNAvailabilityResponse(BaseUseCaseResponseRootData[list[VPNAvailableServerResponse]]):
    pass
