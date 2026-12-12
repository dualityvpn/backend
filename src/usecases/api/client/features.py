from typing import Self
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.client.platform import Platform


class GetClientFeaturesRequest(BaseUseCaseRequest):
    token: Token
    platform: Platform


class ClientFeatures(BaseUseCaseResponseData):
    routing: bool = True
    traffic_limits: bool = True


class GetClientFeaturesUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: GetClientFeaturesRequest,
    ) -> BaseUseCaseResponse[ClientFeatures]:
        features: ClientFeatures = ClientFeatures(
            routing=True,
            traffic_limits=True,
        )
        return BaseUseCaseResponse(value=features)  # noqa
