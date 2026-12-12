import uuid

import httpx
import asyncio
from uuid import uuid4
from sdk.retry import RetryExecutor
from model.account import UserAccount
from model.vpn.access import (
    VPNAUserAccess,
    ServerAccess,
    VPNXrayDualityClientConfig,
    WSRouteConfig,
    TLSRouteConfig,
    VPNTrojanClientConfig,
    POOL_SENTINEL_UUID
)
from model.vpn.server import VPNServer, VPNXRAYDualityNodeManagement
from model.vpn.usage import NetworkUsage
from .node_report import NodeTrafficReport
from sdk.usecase.exception import ApplicationError
from typing import Dict
from uuid import UUID
from logging import getLogger

logger = getLogger("vpn_server.xray_duality")

_shared_client: httpx.AsyncClient | None = None


def _get_shared_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=10,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
    return _shared_client


async def close_shared_client():
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
        _shared_client = None


class RevokeAccessException(Exception):
    pass


class IssueAccessException(Exception):
    pass


class GetStatsException(Exception):
    pass


class ResetStatsException(Exception):
    pass


class RestartServerException(Exception):
    pass


class VPNXRAYDualityAdapter:
    """
    API wrapper for Hifidy server
    """

    def __init__(self, server: VPNServer):
        self.server = server

    @property
    def subdomain(self) -> str:
        try:
            return self.server.server.domain_name.split('.')[0]
        except Exception:
            return "unknown_sub_domain"

    @staticmethod
    def _base_url(address: str, proxy_pass: str) -> str:
        return f"https://{address}/{proxy_pass}"

    async def _restart_server_request(self) -> bool:
        server: VPNXRAYDualityNodeManagement = self.server.server
        client = _get_shared_client()
        try:
            response = await client.post(
                auth=httpx.BasicAuth(self.server.server.user, self.server.server.password),
                url=f"{self._base_url(server.domain_name, server.api_path)}/api/v1/system/restart",
                timeout=8,
            )
        except Exception as e:
            raise RestartServerException() from e
        if response.status_code == 201:
            return True
        elif response.status_code == 400:
            raise RestartServerException("Server returned bad request error")
        else:
            raise RestartServerException(f"Unexpected status code: {response.status_code}")

    async def restart_server(self):
        """
        Restart the VPN server.
        """
        retry = RetryExecutor(
            max_retries=3,
            delay=2,
            errors=[RestartServerException]
        )
        success: bool = await retry(self._restart_server_request)
        return success

    async def _issue_access_request(self, user_uuid: UUID, password: str) -> bool:
        server: VPNXRAYDualityNodeManagement = self.server.server
        client = _get_shared_client()
        try:
            response = await client.post(
                auth=httpx.BasicAuth(self.server.server.user, self.server.server.password),
                url=f"{self._base_url(server.domain_name, server.api_path)}/api/v1/users/",
                json={
                    "uuid": str(user_uuid),
                    "email": str(user_uuid),
                    "inboundTag": "inbound",
                    "password": password
                },
            )
        except Exception as e:
            logger.info(f"[vpn-node:{self.subdomain}] access issue failed, reason: {str(e)}", extra={"user_id": str(user_uuid)})
            raise IssueAccessException() from e
        if response.status_code != 201:
            logger.info(f"[vpn-node:{self.subdomain}] access issue failed, reason: {response.status_code}", extra={"user_id": str(user_uuid)})
            raise IssueAccessException()
        logger.info(f"[vpn-node:{self.subdomain}] access issued", extra={"user_id": str(user_uuid)})
        return True

    async def issue_access(self, for_: UserAccount) -> VPNAUserAccess:
        new_user: UUID = uuid.uuid4()
        retry = RetryExecutor(
            max_retries=3,
            delay=5,
            errors=[IssueAccessException]
        )
        password: str = str(uuid4())
        success: bool = await retry(self._issue_access_request, new_user, password)
        if not success:
            raise ApplicationError(message="Unable to issue access right now, try again later.")

        server: VPNXRAYDualityNodeManagement = self.server.server
        access: VPNAUserAccess = VPNAUserAccess(
            user_id=for_.uuid,
            server_id=self.server.uuid,
            is_active=True,
            server=ServerAccess(
                protocol=self.server.protocol,
                settings=VPNXrayDualityClientConfig(
                    direct_domain=server.domain_name,
                    cdn_domain=server.cdn_domain_name,
                    user_id=new_user,
                    ws_route=WSRouteConfig(
                        path=server.mode.ws_path
                    ),
                    tls_route=TLSRouteConfig(
                        server_name=server.domain_name,
                        alpn=["http/1.1"],
                        insecure=False
                    ),
                    trojan=VPNTrojanClientConfig(
                        address=server.domain_name,
                        password=password,
                        port=server.port
                    )
                )
            )
        )
        return access

    async def issue_pooled_access(self) -> VPNAUserAccess:
        """
        Issue a new access for the pool (no user association).
        Creates credentials on VPN server without user_id binding.
        """
        new_user: UUID = uuid.uuid4()
        retry = RetryExecutor(
            max_retries=3,
            delay=5,
            errors=[IssueAccessException]
        )
        password: str = str(uuid4())
        success: bool = await retry(self._issue_access_request, new_user, password)
        if not success:
            raise IssueAccessException("Unable to provision pooled access")

        server: VPNXRAYDualityNodeManagement = self.server.server
        access: VPNAUserAccess = VPNAUserAccess(
            user_id=POOL_SENTINEL_UUID,  # Sentinel UUID for pooled access
            server_id=self.server.uuid,
            is_active=True,
            is_pooled=True,
            server=ServerAccess(
                protocol=self.server.protocol,
                settings=VPNXrayDualityClientConfig(
                    direct_domain=server.domain_name,
                    cdn_domain=server.cdn_domain_name,
                    user_id=new_user,
                    ws_route=WSRouteConfig(
                        path=server.mode.ws_path
                    ),
                    tls_route=TLSRouteConfig(
                        server_name=server.domain_name,
                        alpn=["http/1.1"],
                        insecure=False
                    ),
                    trojan=VPNTrojanClientConfig(
                        address=server.domain_name,
                        password=password,
                        port=server.port
                    )
                )
            )
        )
        return access

    async def _revoke_access_request(self, user_uuid: UUID) -> bool:
        server: VPNXRAYDualityNodeManagement = self.server.server
        client = _get_shared_client()
        try:
            response = await client.request(
                method="DELETE",
                auth=httpx.BasicAuth(self.server.server.user, self.server.server.password),
                url=f"{self._base_url(server.domain_name, server.api_path)}/api/v1/users/",
                json={
                    "email": str(user_uuid),
                    "inboundTag": "inbound"
                },
            )
        except Exception as e:
            logger.info(f"[vpn-node:{self.subdomain}] access revoke failed, reason: {str(e)}", extra={"user_id": str(user_uuid)})
            raise RevokeAccessException() from e
        if response.status_code == 404:
            # The node does not know the user: there is nothing left to revoke.
            logger.info(f"[vpn-node:{self.subdomain}] access already absent", extra={"user_id": str(user_uuid)})
            return True
        if response.status_code not in [201, 200, 204]:
            logger.info(f"[vpn-node:{self.subdomain}] access revoke failed, reason: {response.status_code}", extra={"user_id": str(user_uuid)})
            return False
        logger.info(f"[vpn-node:{self.subdomain}] access revoked", extra={"user_id": str(user_uuid)})
        return True

    async def revoke_access(self, for_: VPNAUserAccess) -> bool:
        retry = RetryExecutor(
            max_retries=3,
            delay=2,
            errors=[RevokeAccessException]
        )
        success: bool = await retry(self._revoke_access_request, for_.server.settings.user_id)
        return success

    async def health_check(self, server: VPNServer):
        ...

    async def _make_request(self, server: VPNServer):
        ...

    @staticmethod
    def user_traffic_pattern(user_id: UUID) -> str:
        """The name of one client's traffic counters on a node (Xray: ``user>>>name>>>traffic>>>...``)."""
        return f"user>>>{user_id}>>>traffic"

    async def _reset_traffic(self, user_id: UUID) -> bool:
        """Zero one client's traffic counters on the node.

        The node resets every counter whose name contains ``pattern``. Without a pattern that is
        every client's, and what they used since the last poll is lost.
        """
        server: VPNXRAYDualityNodeManagement = self.server.server
        client = _get_shared_client()
        try:
            response = await client.get(
                auth=httpx.BasicAuth(self.server.server.user, self.server.server.password),
                url=f"{self._base_url(server.domain_name, server.api_path)}/api/v1/stats/query",
                params={"pattern": self.user_traffic_pattern(user_id), "reset": "true"},
                timeout=8,
            )
        except Exception as e:
            raise ResetStatsException() from e
        if not response.is_success:
            logger.info(f"[vpn-node:{self.subdomain}] traffic reset failed, reason: {response.status_code}",
                        extra={"user_id": str(user_id)})
            return False
        logger.info(f"[vpn-node:{self.subdomain}] traffic reset", extra={"user_id": str(user_id)})
        return True

    async def reset_traffic(self, for_: VPNAUserAccess) -> bool:
        retry = RetryExecutor(
            max_retries=3,
            delay=2,
            errors=[ResetStatsException]
        )
        success: bool = await retry(self._reset_traffic, for_.server.settings.user_id)
        return success

    async def _get_traffic_stats(self, reset: bool = True) -> Dict:
        server: VPNXRAYDualityNodeManagement = self.server.server
        client = _get_shared_client()
        reset: str = "true" if reset else "false"
        try:
            response = await client.get(
                auth=httpx.BasicAuth(self.server.server.user, self.server.server.password),
                url=f"{self._base_url(server.domain_name, server.api_path)}/api/v1/stats/combined?reset={reset}",
                timeout=8,
            )
            return response.json()
        except Exception as e:
            raise GetStatsException() from e

    async def get_traffic_stats(self, reset: bool = True) -> NetworkUsage:
        retry = RetryExecutor(
            max_retries=2,
            delay=1,
            errors=[GetStatsException]
        )
        data: dict = await retry(self._get_traffic_stats, reset)
        return NodeTrafficReport.model_validate(data).account_usage()
