from typing import Self
from model.vpn.server import VPNServer
from usecases.storage.shortcuts import get_server_storage
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse


class ListServersRequest(BaseUseCaseRequest):
    pass


class ListServersResponse(BaseUseCaseResponseData):
    servers: list[VPNServer]


class ListServersUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: ListServersRequest,
    ) -> BaseUseCaseResponse[ListServersResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"is_deployed": True}))
        servers: list[VPNServer] = await get_server_storage().list(spec=spec)
        return BaseUseCaseResponse(ListServersResponse(
            servers=servers
        ))
