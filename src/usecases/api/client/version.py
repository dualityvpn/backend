from typing import Self
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.client.platform import Platform


class GetLatestClientVersionRequest(BaseUseCaseRequest):
    token: Token
    platform: Platform


class LatestVersion(BaseUseCaseResponseData):
    latest_version: str
    supported_version: str


class GetClientVersionUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: GetLatestClientVersionRequest,
    ) -> BaseUseCaseResponse[LatestVersion]:
        latest_version: LatestVersion = LatestVersion(
            latest_version="3.1",
            supported_version="3.0"
        )
        return BaseUseCaseResponse(value=latest_version)  # noqa
