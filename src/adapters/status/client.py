import logging
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field

from model.vpn.status import ServerStatus
from sdk.security.credentials import BasicAuthCredentials
from settings import Settings


class StatusServiceError(Exception):
    """The status service was not asked (no credentials) or did not give a usable answer."""


class ProxyStatus(BaseModel):
    """One server in the status service's answer, as it sends it."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(description="'<label>:<server id>'")
    stable_id: str = Field(alias="stableId")
    host: str | None = Field(default=None, alias="server")
    latency_ms: int | None = Field(default=None, alias="latencyMs")
    online: bool = False

    def server_status(self) -> ServerStatus:
        _, server_id = self.name.split(":")
        return ServerStatus(
            server_id=UUID(server_id),
            config_id=self.stable_id,
            latency=self.latency_ms,
            healthy=self.online,
            host=self.host,
        )


class ProxiesAnswer(BaseModel):
    """The status service's answer to a request for every server's health."""

    success: bool = False
    data: list[ProxyStatus] = Field(default_factory=list)


class StatusServiceClient:
    """Client of the status service that measures the servers' health."""

    DEFAULT_TIMEOUT = 4.0

    def __init__(self, base_url: str, credentials: BasicAuthCredentials):
        """
        Args:
            base_url: Address of the status service, without a trailing slash.
            credentials: Its HTTP basic auth pair; unset in a deployment that has no status service.
        """
        self.base_url = base_url
        self.credentials = credentials
        self.logger = logging.getLogger(__name__)
        self._http_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT)
        return self._http_client

    async def close(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()

    async def server_statuses(self) -> list[ServerStatus]:
        """Every server's health.

        Raises:
            StatusServiceError: no credentials are set, the service did not answer, or its answer
                is not a success.
        """
        if not self.credentials.is_set:
            raise StatusServiceError("the status service's credentials are not set")
        client = await self._get_client()
        try:
            response = await client.get(f"{self.base_url}/api/v1/proxies", auth=self.credentials.auth())
            answer = ProxiesAnswer.model_validate(response.json())
        except (httpx.HTTPError, ValueError) as error:
            raise StatusServiceError("the status service gave no usable answer") from error
        if not answer.success:
            raise StatusServiceError("the status service reported a failure")
        try:
            return [proxy.server_status() for proxy in answer.data]
        except ValueError as error:
            raise StatusServiceError("the status service named a server without its id") from error


_client: StatusServiceClient | None = None


def get_status_service() -> StatusServiceClient:
    """The status service of this deployment: ``https://<APP_DOMAIN>/status`` with ``STATUS_SERVICE``."""
    global _client
    if _client is None:
        _client = StatusServiceClient(
            base_url=f"https://{Settings.APP_DOMAIN}/status",
            credentials=BasicAuthCredentials.model_validate(Settings.STATUS_SERVICE),
        )
    return _client
