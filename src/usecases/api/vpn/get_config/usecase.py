from typing import Self
from uuid import UUID

from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.usecase.exception import ApplicationError
from model.account import UserAccount
from model.vpn.server import VPNServer
from model.vpn.access import VPNAUserAccess
from model.vpn.protocols import VPNProtocol

from adapters.vpn_server.shadow_socks import VPNOutlineShadowSocksAdapter
from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter

from .request import VPNGetConfigRequest
from .response import (
    VPNSingleOutboundConfig,
    VPNGetConfigResponse,
)
from usecases.storage.shortcuts import get_server_storage, get_vpn_access_storage
from usecases.storage.lock import DMELock
from sdk.lock import Lock
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder

from ..base import BaseVPNUseCase
from ..exceptions import BaseVPNAvailabilityException, UserMustCompleteChallengeBeforeConnecting


class VPNGetConfigUseCase(BaseVPNUseCase):

    IS_TOGGLED_OFF: bool = True

    async def __execute__(
        self: Self,
        request: VPNGetConfigRequest,
    ) -> BaseUseCaseResponse[VPNGetConfigResponse]:
        if self.IS_TOGGLED_OFF:
            raise ApplicationError(message="Please update your app.")

        user: UserAccount | None = await self.find_user_by_user_id(request.token.user_id)
        if not user:
            raise BaseVPNAvailabilityException(status=400, message="Invalid session")
        if user.waiting_for_approval and not user.email_approved:
            raise UserMustCompleteChallengeBeforeConnecting(status=403)

        lock: Lock = DMELock.create_lock(
            resource=str(f"issueAccessUser:{user.uuid}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            assert await _lock.owned()
            return await self.issue_access_main(user, server_id=request.id)

    async def issue_access_main(self, user: UserAccount, server_id: UUID) -> BaseUseCaseResponse[VPNGetConfigResponse]:
        server: VPNServer | None = await self.get_server(server_id)
        if not server:
            raise BaseVPNAvailabilityException(status=404, message="Unknown server requested")
        self.logger.info("Getting config: server_id=%s", server.uuid)
        access: VPNAUserAccess | None = await self.get_existing_access(user=user, server=server)
        if not access:
            access: VPNAUserAccess = await self.issue_access(user, server)

        return BaseUseCaseResponse(self.access_response(access))

    @classmethod
    async def get_server(cls, server_id: UUID) -> VPNServer | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(server_id)}))
        return await get_server_storage().get_single(spec=q)

    @classmethod
    async def get_existing_access(cls, user: UserAccount, server: VPNServer) -> VPNAUserAccess | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"user_id": str(user.uuid), "server_id": str(server.uuid)}))
        return await get_vpn_access_storage().get_single(spec=q)

    @classmethod
    async def issue_access(cls, user: UserAccount, server: VPNServer) -> VPNAUserAccess:
        _map = {
            VPNProtocol.outline: VPNOutlineShadowSocksAdapter,
            VPNProtocol.xray_duality: VPNXRAYDualityAdapter,
        }
        adapter = _map.get(server.protocol)

        lock: Lock = DMELock.create_lock(
            resource=str(f"issueAccessServer:{user.uuid}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            # Lock every request per server
            # Some backends require to flush files on disk
            assert await _lock.owned()
            access: VPNAUserAccess = await adapter(server=server).issue_access(for_=user)
            await get_vpn_access_storage().create(access)
            return access

    @classmethod
    def access_response(cls, access: VPNAUserAccess) -> VPNGetConfigResponse:
        proto: VPNProtocol = access.server.protocol
        if proto == VPNProtocol.outline:
            return cls.access_response_outline(access)
        elif proto == VPNProtocol.xray_duality:
            return cls.access_response_xray_duality(access)
        raise RuntimeError(f"Unknown proto: {proto}")

    @classmethod
    def access_response_outline(cls, access: VPNAUserAccess) -> VPNGetConfigResponse:
        return VPNGetConfigResponse(
            [VPNSingleOutboundConfig(
                protocol=VPNProtocol.shadowsocks,
                settings=access.server.settings,
                tag="shadowsocks_out"
            )]
        )

    @classmethod
    def access_response_xray_duality(cls, access: VPNAUserAccess) -> VPNGetConfigResponse:
        chain = VPNSingleOutboundConfig(
            protocol=VPNProtocol.chain,
            settings=dict(
                actors=[
                    "trojan_tls",
                    "trojan_ws",
                    "plain_trojan"
                ]
            ),
            tag="full_route"
        )
        tls = VPNSingleOutboundConfig(
            protocol=VPNProtocol.tls,
            settings=dict(
                server_name=access.server.settings.tls_route.server_name,
                insecure=access.server.settings.tls_route.insecure,
                alpn=access.server.settings.tls_route.alpn
            ),
            tag="trojan_tls"
        )
        ws = VPNSingleOutboundConfig(
            protocol=VPNProtocol.ws,
            settings=dict(
                path=access.server.settings.ws_route.path
            ),
            tag="trojan_ws"
        )
        trojan = VPNSingleOutboundConfig(
            protocol=VPNProtocol.trojan,
            settings=dict(
                address=access.server.settings.trojan.address,
                port=access.server.settings.trojan.port,
                password=access.server.settings.trojan.password
            ),
            tag="plain_trojan"
        )
        return VPNGetConfigResponse([chain, tls, ws, trojan])
