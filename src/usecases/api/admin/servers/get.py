from typing import Self
from uuid import UUID
from model.vpn.server import VPNServer
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class GetServerInfoRequest(BaseUseCaseRequest):
    server_id: UUID


class GetServerInfoResponse(BaseUseCaseResponseData):
    server: VPNServer


class GetServerInfoUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: GetServerInfoRequest,
    ) -> BaseUseCaseResponse[GetServerInfoResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.server_id), "is_deployed": True}))
        server: VPNServer | None = await get_server_storage().get_single(spec=spec)
        if not server:
            raise ApplicationError(status=404, message="Server not found")
        return BaseUseCaseResponse(GetServerInfoResponse(server=server))
