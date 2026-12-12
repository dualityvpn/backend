import asyncio
import time
from urllib.parse import quote
from typing import Self
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder

from model.vpn.protocols import VPNProtocol
from model.vpn.server import VPNServer
from model.account import UserAccount, UserType
from model.vpn.access import VPNAUserAccess, VPNXrayDualityClientConfig
from usecases.storage.shortcuts import get_server_storage, get_vpn_access_storage

from settings import Settings
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.usecase.exception import ApplicationError

from .request import SubscribeDualityNodesListRequest
from .response import SubscribeDualityNodesListResponse
from usecases.access_control.base import BaseVPNManagementUseCase
from usecases.api.vpn.v3.get_config.usecase import VPNGetVPNConfigV3UseCase


class SubscribeDualityNodesListUseCase(BaseVPNManagementUseCase):
    """Terraform server destroyed hook"""

    async def __execute__(
        self: Self,
        request: SubscribeDualityNodesListRequest,
    ) -> BaseUseCaseResponse[SubscribeDualityNodesListResponse]:
        if request.access_key != Settings.DISCOVERY_KEY:
            raise ApplicationError(status=403, message='basic is limited')

        servers_to_monitor: AndQueryUnit = AndQueryUnit()
        servers_to_monitor.add(QueryBuilder({"protocol": VPNProtocol.xray_duality.value}))
        servers_to_monitor.add(QueryBuilder({"is_deployed": True}))
        servers: list[VPNServer] = await get_server_storage().list(spec=servers_to_monitor)

        raw_task_list = await asyncio.gather(*[self.get_access(s) for s in servers])    # noqa
        access_list: list[VPNAUserAccess] = [access for access in raw_task_list if access is not None]

        urls: list[str] = list()
        for access in access_list:
            urls.append(self.create_subscription_url(access))

        if not urls:
            raise ApplicationError(status=404)

        return BaseUseCaseResponse(SubscribeDualityNodesListResponse(links=urls))

    async def get_access(self, server: VPNServer) -> VPNAUserAccess | None:
        try:
            t0 = time.perf_counter()
            system_user: UserAccount = self.admin_user()
            t1 = time.perf_counter()
            access: VPNAUserAccess | None = await self.get_existing_access(user=system_user, server=server)
            t2 = time.perf_counter()
            self.logger.debug(f"[TIMING] server={server.uuid} admin_user={((t1-t0)*1000):.1f}ms get_existing_access={((t2-t1)*1000):.1f}ms")    # noqa
            if not access:
                access: VPNAUserAccess = await VPNGetVPNConfigV3UseCase.issue_access(user=system_user, server=server)
            return access
        except Exception as e:   # noqa
            return None

    @classmethod
    def create_subscription_url(cls, access: VPNAUserAccess, name: str | None = None) -> str:
        """
        The trojan:// share link of one access.

        Args:
            access: Credentials of a user on a server
            name: Name the client shows for the server (any text); the node's
                host label and server id when omitted, as monitoring expects
        """
        # trojan only!
        settings: VPNXrayDualityClientConfig = access.server.settings
        host: str = settings.tls_route.server_name
        server_tag: str = quote(name, safe="") if name else f"{host.split('.')[0]}:{access.server_id}"
        ws_path: str = settings.ws_route.path
        if "/" in ws_path:
            ws_path = ws_path.replace("/", "")
        params = {
            "security": "tls",
            "type": "ws",
            "allowInsecure":  str(settings.tls_route.insecure).lower(),
            "alpn": ",".join(settings.tls_route.alpn),
            "sni": host,
            "host": host,
            "path": ws_path
        }
        query = "&".join(f"{key}={quote(str(value), safe='')}" for key, value in params.items())
        trojan_url = f"trojan://{settings.trojan.password}@{host}:{settings.trojan.port}?{query}#{server_tag}"
        return trojan_url

    @classmethod
    async def get_existing_access(cls, user: UserAccount, server: VPNServer) -> VPNAUserAccess | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"user_id": str(user.uuid), "server_id": str(server.uuid), "is_active": True}))
        return await get_vpn_access_storage().get_single(spec=q)
