from typing import Self
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.geolocation import LocationInfo
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.client.platform import Platform


class ClientConnectionTouchRequest(BaseUseCaseRequest):
    token: Token
    platform: Platform
    location: LocationInfo | None = None


class ClientConnectionTouchResponse(BaseUseCaseResponseData):
    location_info: LocationInfo | None = None


class ClientTouchUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: ClientConnectionTouchRequest,
    ) -> BaseUseCaseResponse[ClientConnectionTouchResponse]:
        response: ClientConnectionTouchResponse = ClientConnectionTouchResponse(location_info=request.location)
        if not request.location:
            request.location = LocationInfo.default()
        self.logger.info(
            f"Client touch from: {request.location.country_code} -> {request.platform.value}. "
            f"is_mobile: {request.location.is_mobile_isp}"
        )
        return BaseUseCaseResponse(value=response)  # noqa
