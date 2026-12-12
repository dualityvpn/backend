from pydantic import Field
from typing import Self
from uuid import UUID
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from model.vpn.server import VPNServer
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError


class EnableServerRequest(BaseUseCaseRequest):
    server_id: UUID


class EnableServerResponse(BaseUseCaseResponseData):
    success: bool = Field(default=True)


class EnableServerUseCase(BaseUseCase):

    async def __execute__(
        self: Self,
        request: EnableServerRequest,
    ) -> BaseUseCaseResponse[EnableServerResponse]:
        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.server_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            spec = AndQueryUnit()
            spec.add(QueryBuilder({"uuid": str(request.server_id)}))
            server: VPNServer | None = await get_server_storage().get_single(spec=spec)
            if not server:
                raise ApplicationError(status=404, message="Server not found")
            if not server.is_deployed:
                raise ApplicationError(status=400, message="Server is not deployed")
            if server.is_available:
                raise ApplicationError(status=400, message="Server already enabled")
            server.is_available = True
            await get_server_storage().update(server, spec)
            return BaseUseCaseResponse(EnableServerResponse())
