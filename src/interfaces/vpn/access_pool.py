import asyncio
import logging
from uuid import UUID
from datetime import datetime
from pytz import UTC
from typing import Optional

from model.vpn.access import VPNAUserAccess, POOL_SENTINEL_UUID
from model.vpn.server import VPNServer
from model.vpn.protocols import VPNProtocol
from usecases.storage.shortcuts import get_vpn_access_storage
from usecases.storage.lock import DMELock
from sdk.storage import get_db_gateway
from settings import Settings

logger = logging.getLogger("interfaces.vpn.access_pool")


class AccessPoolInterface:
    """
    Service for managing pre-provisioned VPN access pool.
    Uses MongoDB findOneAndUpdate for atomic claim operations.
    """

    def __init__(self, server: VPNServer):
        self.server = server
        self._storage = None

    @property
    def storage(self):
        if self._storage is None:
            self._storage = get_vpn_access_storage()
        return self._storage

    @property
    def _collection(self):
        """Direct access to MongoDB collection for atomic operations."""
        return self.storage.gateway[VPNAUserAccess.identity()]

    async def get_pool_size(self) -> int:
        """Get current number of free accesses in the pool for this server."""
        count = await self._collection.count_documents({
            "server_id": str(self.server.uuid),
            "is_pooled": True,
            "user_id": str(POOL_SENTINEL_UUID),
            "is_active": True
        })
        return count

    async def claim_access(self, user_id: UUID) -> Optional[VPNAUserAccess]:
        """
        Atomically claim a free access from the pool.
        Uses findOneAndUpdate with return_document for atomicity.
        Returns None if pool is empty.
        """
        from pymongo import ReturnDocument

        now = datetime.now(UTC)

        result = await self._collection.find_one_and_update(
            filter={
                "server_id": str(self.server.uuid),
                "is_pooled": True,
                "user_id": str(POOL_SENTINEL_UUID),
                "is_active": True
            },
            update={
                "$set": {
                    "user_id": str(user_id),
                    "is_pooled": False,
                    "claimed_at": now.isoformat()
                }
            },
            return_document=ReturnDocument.AFTER,
            sort=[("created_at", 1)]  # FIFO: oldest first
        )

        if result:
            logger.info(f"Claimed pooled access for user {user_id} on server {self.server.uuid}")
            return VPNAUserAccess.model_validate(result)
        return None

    async def provision_single_access(self) -> Optional[VPNAUserAccess]:
        """
        Provision a single new access to the pool.
        Returns the created access or None on failure.
        """
        adapter = self._get_adapter()
        if not adapter:
            logger.warning(f"No adapter available for server {self.server.uuid} ({self.server.protocol})")
            return None

        lock = DMELock.create_lock(
            resource=f"poolProvision:{self.server.uuid}",
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            if not await _lock.owned():
                logger.warning(f"Could not acquire lock for pool provision on server {self.server.uuid}")
                return None

            try:
                access = await adapter.issue_pooled_access()
                await self.storage.create(access)
                logger.info(f"Provisioned pooled access for server {self.server.uuid}")
                return access
            except Exception as e:
                logger.error(f"Failed to provision pooled access for server {self.server.uuid}: {e}")
                return None

    async def provision_batch_accesses(self, count: int, max_concurrency: int = 5) -> list[VPNAUserAccess]:
        """
        Provision multiple accesses under a single lock with parallel HTTP requests.

        Args:
            count: Number of accesses to provision
            max_concurrency: Maximum concurrent HTTP requests to VPN server

        Returns:
            List of successfully provisioned accesses
        """
        adapter = self._get_adapter()
        if not adapter or count <= 0:
            return []

        lock = DMELock.create_lock(
            resource=f"poolProvision:{self.server.uuid}",
            timeout=30 + (count * 5),
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            if not await _lock.owned():
                logger.warning(f"Could not acquire lock for batch provision on server {self.server.uuid}")
                return []

            semaphore = asyncio.Semaphore(max_concurrency)

            async def provision_one() -> Optional[VPNAUserAccess]:
                async with semaphore:
                    try:
                        return await adapter.issue_pooled_access()
                    except Exception as e:
                        logger.error(f"Failed to provision pooled access: {e}")
                        return None

            results = await asyncio.gather(*[provision_one() for _ in range(count)])

            accesses = []
            for access in results:
                if access is not None:
                    try:
                        await self.storage.create(access)
                        accesses.append(access)
                    except Exception as e:
                        logger.error(f"Failed to store provisioned access: {e}")

            logger.info(f"Batch provisioned {len(accesses)}/{count} accesses for server {self.server.uuid}")
            return accesses

    async def ensure_pool_level(self, target_size: int = None) -> int:
        """
        Ensure pool has at least target_size free accesses.
        Returns number of newly provisioned accesses.
        """
        target = target_size or Settings.ACCESS_POOL_DEFAULT_SIZE
        current = await self.get_pool_size()
        needed = max(0, target - current)

        if needed == 0:
            logger.debug(f"Pool for server {self.server.uuid} is at target level ({current}/{target})")
            return 0

        logger.info(f"Pool replenishment needed for server {self.server.uuid}: current={current}, target={target}, needed={needed}")

        accesses = await self.provision_batch_accesses(needed)
        provisioned = len(accesses)

        logger.info(
            f"Pool replenishment complete for {self.server.uuid}: "
            f"target={target}, was={current}, provisioned={provisioned}, now={current + provisioned}"
        )
        return provisioned

    async def get_pool_status(self) -> dict:
        """Get comprehensive pool status for monitoring."""
        pool_size = await self.get_pool_size()
        return {
            "server_id": str(self.server.uuid),
            "protocol": self.server.protocol.value,
            "pool_size": pool_size,
            "target_size": Settings.ACCESS_POOL_DEFAULT_SIZE,
            "min_size": Settings.ACCESS_POOL_MIN_SIZE,
            "is_healthy": pool_size >= Settings.ACCESS_POOL_MIN_SIZE
        }

    def _get_adapter(self):
        """Get appropriate adapter for server protocol."""
        from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter

        adapter_map = {
            VPNProtocol.xray_duality: VPNXRAYDualityAdapter,
        }
        adapter_class = adapter_map.get(self.server.protocol)
        if adapter_class:
            return adapter_class(server=self.server)
        return None
