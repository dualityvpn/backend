from typing import Self
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.client.platform import Platform


class ConnectionReportRequest(BaseUseCaseRequest):
    token: Token
    platform: Platform


class ConnectionReportResponse(BaseUseCaseResponseData):
    pass


class ConnectionReportUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: ConnectionReportRequest,
    ) -> BaseUseCaseResponse[ConnectionReportResponse]:
        response: ConnectionReportResponse = ConnectionReportResponse()
        return BaseUseCaseResponse(value=response)  # noqa
