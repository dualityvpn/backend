from uuid import UUID
from typing import Optional
from datetime import datetime
from pydantic import Field
from pytz import UTC
from sdk.domain import BaseDomain
from pydantic.networks import IPv4Address   # noqa
from .protocols import VPNProtocol

# Sentinel UUID for pooled/unclaimed access
POOL_SENTINEL_UUID = UUID("00000000-0000-0000-0000-000000000000")


class VPNOutlineClientConfig(BaseDomain):
    address: IPv4Address
    port: int
    method: str
    password: str


class TLSRouteConfig(BaseDomain):
    server_name: str
    insecure: bool
    alpn: list[str]


class WSRouteConfig(BaseDomain):
    path: str


class VPNTrojanClientConfig(BaseDomain):
    address: str
    port: int
    password: str


class VPNXrayDualityClientConfig(BaseDomain):
    user_id: UUID   # also password
    direct_domain: str
    cdn_domain: str
    tls_route: TLSRouteConfig
    ws_route: WSRouteConfig
    trojan: VPNTrojanClientConfig


class ServerAccess(BaseDomain):
    protocol: VPNProtocol
    settings: VPNOutlineClientConfig | VPNXrayDualityClientConfig


class VPNAUserAccess(BaseDomain):
    user_id: UUID = POOL_SENTINEL_UUID  # Defaults to sentinel for pooled access
    server_id: UUID
    server: ServerAccess
    is_active: bool

    # Pool management fields
    is_pooled: bool = False  # True if this is a pre-provisioned access
    claimed_at: Optional[datetime] = None  # When user claimed this access
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def identity(cls) -> str:
        return "access"

    @property
    def is_sentinel(self) -> bool:
        """Check if this access uses the sentinel (unclaimed pool access)."""
        return self.user_id == POOL_SENTINEL_UUID

    def claim(self, user_id: UUID) -> None:
        """Claim this pooled access for a specific user."""
        self.user_id = user_id
        self.is_pooled = False
        self.claimed_at = datetime.now(UTC)
