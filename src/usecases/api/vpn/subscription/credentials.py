"""The servers of a subscription and the user's credentials on them (docs/TELEGRAM.md, "Subscription URL")."""
import asyncio
import hashlib
from dataclasses import dataclass
from typing import TypeVar
from uuid import UUID

from model.account import UserAccount
from model.vpn.access import VPNAUserAccess
from model.vpn.protocols import VPNProtocol
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer
from sdk.lock import Lock, LockError
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.utils import fire_and_forget
from settings import Settings
from usecases.storage.lock import DMELock
from usecases.storage.shortcuts import get_region_storage, get_vpn_access_storage

from ..v3.get_config.usecase import VPNGetVPNConfigV3UseCase
from .issue_slots import IssueSlots, Slot

Item = TypeVar("Item")


@dataclass
class RegionServers:
    region: VPNRegion
    servers: list[VPNServer]


def _pick(user: UserAccount, salt: str, items: list[Item]) -> Item:
    """The same item for every fetch of the same account, spread over the items across accounts."""
    digest = hashlib.sha256(f"{user.uuid}:{salt}".encode("utf-8")).digest()
    return items[int.from_bytes(digest[:8], "big") % len(items)]


class SubscriptionCredentials(VPNGetVPNConfigV3UseCase):

    async def regions_for(self, user: UserAccount) -> list[RegionServers]:
        """Every available region with the servers the user's tier allows, premium regions last."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"is_available": True, "servers": {"$ne": []}}))
        regions: list[VPNRegion] = await get_region_storage().list(spec=spec)
        wanted: list[UUID] = [server_id for region in regions for server_id in region.servers]
        if not wanted:
            return []
        servers: dict[UUID, VPNServer] = {
            server.uuid: server
            for server in await self.get_servers(wanted, is_premium=user.tier.is_premium)
            if server.protocol == VPNProtocol.xray_duality
        }
        result: list[RegionServers] = []
        for region in sorted(regions, key=lambda r: (r.is_premium, r.country_code)):
            allowed = [servers[server_id] for server_id in region.servers if server_id in servers]
            if allowed:
                result.append(RegionServers(region, allowed))
        return result

    @staticmethod
    def server_of(user: UserAccount, region: VPNRegion, servers: list[VPNServer]) -> VPNServer:
        """The one server of a region a subscription is given credentials on."""
        return _pick(user, str(region.id), servers)

    def to_issue(
            self,
            user: UserAccount,
            regions: list[RegionServers],
            bridges: list[VPNServer],
            access: dict[UUID, VPNAUserAccess],
    ) -> list[VPNServer]:
        """One bridge when the config is bridged and the account has none, then one server per region it has none in."""
        wanted: list[VPNServer] = []
        if bridges and not any(bridge.uuid in access for bridge in bridges):
            wanted.append(_pick(user, "bridge", bridges))
        for entry in regions:
            if not any(server.uuid in access for server in entry.servers):
                wanted.append(self.server_of(user, entry.region, entry.servers))
        return wanted

    async def access_for(
            self,
            user: UserAccount,
            regions: list[RegionServers],
            bridges: list[VPNServer],
    ) -> dict[UUID, VPNAUserAccess]:
        """The user's credentials on the servers of the subscription, by server id: all existing ones, a few new."""
        everything: list[VPNServer] = bridges + [server for entry in regions for server in entry.servers]
        access: dict[UUID, VPNAUserAccess] = await self.existing_access(user, everything)
        wanted: list[VPNServer] = self.to_issue(user, regions, bridges, access)
        wanted = wanted[:Settings.SUBSCRIPTION_MAX_ISSUE_PER_REQUEST]
        if wanted:
            await self.issue_wanted(user, wanted, access)
        return access

    async def issue_wanted(self, user: UserAccount, wanted: list[VPNServer], access: dict[UUID, VPNAUserAccess]) -> None:
        """Issue credentials on ``wanted`` into ``access``, waiting at most SUBSCRIPTION_ISSUE_TIMEOUT."""
        lock: Lock = DMELock.create_lock(
            resource=f"issueAccessUser:{user.uuid}",   # the lock of the config endpoints
            timeout=30,
            blocking=True,
            blocking_timeout=3,
        )
        try:
            async with lock:
                tasks = {asyncio.ensure_future(self.issue_one(user, server)): server for server in wanted}
                done, pending = await asyncio.wait(tasks, timeout=Settings.SUBSCRIPTION_ISSUE_TIMEOUT)
                for task in done:
                    issued: VPNAUserAccess | None = task.result()
                    if issued:
                        access[tasks[task].uuid] = issued
                # Not cancelled: a credential half-created on a node would be
                # lost. They finish on their own and are found at the next refresh.
                for task in pending:
                    fire_and_forget(task, name=f"subscription_issue:{tasks[task].uuid}")
        except LockError:
            # Another request of the same user is issuing right now: serve what there is.
            self.logger.info("subscription: issue skipped, user is being served elsewhere: user_id=%s", user.uuid)

    async def issue_one(self, user: UserAccount, server: VPNServer) -> VPNAUserAccess | None:
        """One credential, if the service-wide limit on concurrent subscription issuing has room. Never raises."""
        slot: Slot | None = await IssueSlots.take()
        if slot is None:
            return None
        try:
            return await self.issue_access(user, server)
        except Exception as e:  # noqa
            self.logger.warning(
                "subscription: access not issued (%s): server_id=%s", type(e).__name__, server.uuid,
                extra={"user_id": str(user.uuid)},
            )
            return None
        finally:
            await IssueSlots.give_back(slot)

    @staticmethod
    async def existing_access(user: UserAccount, servers: list[VPNServer]) -> dict[UUID, VPNAUserAccess]:
        if not servers:
            return {}
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user.uuid), "is_active": True}))
        spec.add(QueryBuilder({"server_id": {"$in": [str(server.uuid) for server in servers]}}))
        found: dict[UUID, VPNAUserAccess] = {}
        for access in await get_vpn_access_storage().list(spec=spec):
            found.setdefault(access.server_id, access)
        return found
