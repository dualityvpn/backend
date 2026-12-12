import asyncio
import logging
from dataclasses import dataclass
from uuid import UUID

from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter
from model.vpn.access import VPNAUserAccess
from model.vpn.protocols import VPNProtocol
from model.vpn.server import VPNServer
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import get_server_storage, get_vpn_access_storage

logger = logging.getLogger(__name__)


@dataclass
class RevocationResult:
    revoked: int = 0
    failed: int = 0

    @property
    def complete(self) -> bool:
        return self.failed == 0


class UserAccessRevocation:
    """
    Removes a user's credentials from VPN nodes without touching the account itself.

    A credential counts as revoked only when its node confirmed the removal; only
    then is the stored access marked inactive. One that could not be removed stays
    active in storage, so the caller can run this again until ``complete``.
    (Only xray_duality nodes are supported, as everywhere else.)
    """

    def __init__(self, user_id: UUID):
        """
        Args:
            user_id: The account whose node credentials are revoked
        """
        self.user_id = user_id

    async def revoke(self, forget_failed: bool = False) -> RevocationResult:
        """
        Args:
            forget_failed: Mark an access inactive even when its node did not
                confirm the removal (last resort after repeated failures)

        Returns:
            How many credentials were revoked and how many are still on a node
        """
        access_list: list[VPNAUserAccess] = await self._active_access()
        if not access_list:
            return RevocationResult()
        servers: dict[UUID, VPNServer] = await self._servers({a.server_id for a in access_list})

        result = RevocationResult()
        outcomes = await asyncio.gather(
            *[
                self._revoke_one(access, servers.get(access.server_id), forget_failed)
                for access in access_list
            ],
            return_exceptions=True,
        )
        for outcome in outcomes:
            if outcome is True:
                result.revoked += 1
            else:
                result.failed += 1
        return result

    async def _revoke_one(self, access: VPNAUserAccess, server: VPNServer | None, forget_failed: bool) -> bool:
        removed: bool = server is None
        if server is not None:
            try:
                removed = bool(await VPNXRAYDualityAdapter(server=server).revoke_access(access))
            except Exception as e:  # noqa
                logger.warning(
                    "access revoke failed (%s): server_id=%s", type(e).__name__, access.server_id,
                    extra={"user_id": str(self.user_id)},
                )
        if removed or forget_failed:
            await self._mark_inactive(access)
        return removed

    async def _active_access(self) -> list[VPNAUserAccess]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(self.user_id)}))
        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"server.protocol": VPNProtocol.xray_duality.value}))
        return await get_vpn_access_storage().list(spec=spec)

    @staticmethod
    async def _servers(server_ids: set[UUID]) -> dict[UUID, VPNServer]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": {"$in": [str(s) for s in server_ids]}}))
        return {server.uuid: server for server in await get_server_storage().list(spec=spec)}

    async def _mark_inactive(self, access: VPNAUserAccess) -> None:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(self.user_id)}))
        spec.add(QueryBuilder({"server_id": str(access.server_id)}))
        spec.add(QueryBuilder({"server.settings.user_id": str(access.server.settings.user_id)}))
        await get_vpn_access_storage().update_custom(spec=spec, custom_update_set={"$set": {"is_active": False}})
