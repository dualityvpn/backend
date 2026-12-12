from typing import Self
from uuid import UUID, uuid4

from pydantic import Field, field_validator

from model.vpn.region import VPNRegion
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from usecases.storage.shortcuts import get_region_storage


class CreateRegionRequest(BaseUseCaseRequest):
    country_code: str
    is_premium: bool = Field(default=False)

    @field_validator("country_code")
    @classmethod
    def two_letter_code(cls, value: str) -> str:
        code = value.strip().upper()
        if len(code) != 2 or not code.isalpha() or not code.isascii():
            raise ValueError("country_code is a two-letter ISO 3166-1 code, e.g. DE")
        return code


class CreateRegionResponse(BaseUseCaseResponseData):
    region_id: UUID
    country_code: str
    is_premium: bool
    is_available: bool


class CreateRegionUseCase(BaseUseCase):
    """A region is a country the service has servers in. A server can register (the discovery
    endpoint) only for a country that has a region, so a new deployment starts here."""

    async def __execute__(
            self: Self,
            request: CreateRegionRequest,
    ) -> BaseUseCaseResponse[CreateRegionResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"country_code": request.country_code}))
        existing: VPNRegion | None = await get_region_storage().get_single(spec=spec)
        if existing:
            raise ApplicationError(status=409, message=f"Region {request.country_code} already exists: {existing.id}")
        region = VPNRegion(
            id=uuid4(),
            country_code=request.country_code,
            is_premium=request.is_premium,
            is_available=True,
            servers=[],
        )
        await get_region_storage().create(region)
        return BaseUseCaseResponse(CreateRegionResponse(
            region_id=region.id,
            country_code=region.country_code,
            is_premium=region.is_premium,
            is_available=region.is_available,
        ))
