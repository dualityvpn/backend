from typing import List
from pydantic import BaseModel
from sdk.usecase.use_case import BaseUseCaseResponse, BaseUseCase
from model.vpn.server import VPNServer
from model.vpn.protocols import VPNProtocol
from interfaces.vpn import AccessPoolInterface
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from settings import Settings


class PoolStatusResponse(BaseModel):
    servers: List[dict]
    total_pool_size: int
    healthy_servers: int
    unhealthy_servers: int
    pool_enabled: bool


class GetPoolStatusUseCase(BaseUseCase):
    """Get pool status for all servers."""

    async def __execute__(self, request=None) -> BaseUseCaseResponse[PoolStatusResponse]:
        if not Settings.ACCESS_POOL_ENABLED:
            return BaseUseCaseResponse(PoolStatusResponse(
                servers=[],
                total_pool_size=0,
                healthy_servers=0,
                unhealthy_servers=0,
                pool_enabled=False
            ))

        q = AndQueryUnit()
        q.add(QueryBuilder({
            "protocol": VPNProtocol.xray_duality.value,
            "is_available": True,
            "is_bridge": {"$ne": True}
        }))

        servers: List[VPNServer] = await get_server_storage().list(q)

        statuses = []
        total_pool = 0
        healthy = 0

        for server in servers:
            pool_interface = AccessPoolInterface(server)
            status = await pool_interface.get_pool_status()
            statuses.append(status)
            total_pool += status["pool_size"]
            if status["is_healthy"]:
                healthy += 1

        return BaseUseCaseResponse(PoolStatusResponse(
            servers=statuses,
            total_pool_size=total_pool,
            healthy_servers=healthy,
            unhealthy_servers=len(servers) - healthy,
            pool_enabled=True
        ))