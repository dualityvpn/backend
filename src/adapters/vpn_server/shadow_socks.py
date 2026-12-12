import httpx
import typing
from uuid import UUID, uuid4
from model.account import UserAccount
from model.vpn.access import VPNAUserAccess, ServerAccess, VPNOutlineClientConfig
from model.vpn.server import VPNServer
from dataclasses import dataclass


@dataclass
class OutlineKey:
    """
    Describes a key in the Outline server
    """

    key_id: str
    name: str
    password: str
    port: int
    method: str
    access_url: str
    used_bytes: int
    data_limit: typing.Optional[int]

    def __init__(self, response: dict, metrics: dict = None):
        self.key_id = response.get("id")
        self.name = response.get("name")
        self.password = response.get("password")
        self.port = response.get("port")
        self.method = response.get("method")
        self.access_url = response.get("accessUrl")
        self.used_bytes = (
            metrics.get("bytesTransferredByUserId").get(response.get("id"))
            if metrics
            else 0
        )
        self.data_limit = response.get("dataLimit", {}).get("bytes")


class VPNOutlineShadowSocksAdapter:
    """
    API wrapper for Outline VPN
    """
    DEFAULT_METHOD = "chacha20-ietf-poly1305"

    def __init__(self, server: VPNServer):
        self.server = server

    async def issue_access(self, for_: UserAccount) -> VPNAUserAccess:
        _password = str(uuid4())
        api = httpx.AsyncClient(verify=False)
        async with api as client:
            response = await client.put(
                url=f"{self.server.server.api_url}/access-keys/{str(for_.uuid)}",
                json=dict(
                    name=for_.email,
                    method=self.DEFAULT_METHOD,
                    password=_password,
                    port=self.server.server.keys_port,
                    id=str(for_.uuid),
                )
            )

            if response.status_code != 201:
                raise Exception(f"Unable to issue access for: {for_.uuid}")

        # key = response.json()
        # outline_key = OutlineKey(key)

        access: VPNAUserAccess = VPNAUserAccess(
            user_id=for_.uuid,
            server_id=self.server.uuid,
            is_active=True,
            server=ServerAccess(
                protocol=self.server.protocol,
                settings=VPNOutlineClientConfig(
                    address=self.server.server.address,
                    port=self.server.server.keys_port,
                    method=self.DEFAULT_METHOD,
                    password=_password,
                )
            )
        )
        return access

    async def revoke_access(self, for_: UserAccount, from_: VPNServer) -> VPNAUserAccess:
        ...

    async def health_check(self, server: VPNServer):
        ...

    async def _make_request(self, server: VPNServer):
        ...
