"""Service for admin operations wrapping use cases."""
import asyncio
import logging
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import clickhouse_connect

from settings import Settings
from model.vpn.server import VPNServer
from model.vpn.region import VPNRegion
from model.vpn.status import ServerStatus
from usecases.storage.shortcuts import get_server_storage, get_region_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import ApplicationError

# Use cases
from usecases.api.admin.servers.list_servers import ListServersUseCase, ListServersRequest
from usecases.api.admin.servers.enable import EnableServerUseCase, EnableServerRequest
from usecases.api.admin.servers.disable import DisableServerUseCase, DisableServerRequest
from usecases.api.admin.regions.list_regions import ListRegionsUseCase, ListRegionsRequest
from usecases.api.admin.regions.enable import EnableRegionUseCase, EnableRegionRequest
from usecases.api.admin.regions.disable import DisableRegionUseCase, DisableRegionRequest
from usecases.api.admin.regions.server_add import AddServerToRegionUseCase, AddServerToRegionRequest
from usecases.api.admin.regions.server_remove import RemoveServerFromRegionUseCase, RemoveServerFromRegionRequest

from .status_service import StatusService
from .traffic_report_service import ServerTrafficStats, UserTrafficStats


logger = logging.getLogger(__name__)


@dataclass
class ServerWithDetails:
    """Server with health status and traffic data."""
    server: VPNServer
    health: Optional[ServerStatus] = None
    traffic: Optional[ServerTrafficStats] = None


class AdminService:
    """Service for admin operations wrapping use cases."""

    _clickhouse_client = None

    @classmethod
    def _get_clickhouse_client(cls):
        """Get or create ClickHouse client (lazy initialization)."""
        if cls._clickhouse_client is None:
            cls._clickhouse_client = clickhouse_connect.get_client(
                **Settings.CLICKHOUSE_DATABASE,
                database='staging' if Settings.ENVIRONMENT != "production" else "production",
            )
        return cls._clickhouse_client

    # ========================
    # UUID Resolution (for short callback data)
    # ========================

    @classmethod
    async def find_region_by_short_id(cls, short_id: str) -> Optional[VPNRegion]:
        """Find region by short UUID prefix (first 12 chars, no hyphens)."""
        regions = await cls.list_regions()
        for region in regions:
            full_id = str(region.id).replace("-", "")
            if full_id.startswith(short_id):
                return region
        return None

    @classmethod
    async def find_server_by_short_id(cls, short_id: str) -> Optional[VPNServer]:
        """Find server by short UUID prefix (first 12 chars, no hyphens)."""
        servers = await cls.list_servers()
        for server in servers:
            full_id = str(server.uuid).replace("-", "")
            if full_id.startswith(short_id):
                return server
        return None

    @classmethod
    async def find_server_in_region_by_short_id(
        cls, region_id: UUID, short_id: str
    ) -> Optional[VPNServer]:
        """Find server in region by short UUID prefix."""
        servers = await cls.get_servers_in_region(region_id)
        for server in servers:
            full_id = str(server.uuid).replace("-", "")
            if full_id.startswith(short_id):
                return server
        return None

    # ========================
    # Server Operations
    # ========================

    @staticmethod
    async def list_servers() -> list[VPNServer]:
        """Get all deployed servers."""
        response = await ListServersUseCase().execute(ListServersRequest())
        return response.value.servers

    @staticmethod
    async def get_server(server_id: UUID) -> Optional[VPNServer]:
        """Get single server by UUID."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(server_id), "is_deployed": True}))
        server: VPNServer | None = await get_server_storage().get_single(spec=spec)
        return server

    @staticmethod
    async def enable_server(server_id: UUID) -> tuple[bool, str]:
        """Enable a server. Returns (success, message)."""
        try:
            await EnableServerUseCase().execute(EnableServerRequest(server_id=server_id))
            return True, "Server enabled successfully"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to enable server {server_id}: {e}")
            return False, str(e)

    @staticmethod
    async def disable_server(server_id: UUID) -> tuple[bool, str]:
        """Disable a server. Returns (success, message)."""
        try:
            await DisableServerUseCase().execute(DisableServerRequest(server_id=server_id))
            return True, "Server disabled successfully"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to disable server {server_id}: {e}")
            return False, str(e)

    @classmethod
    async def get_server_with_health(
        cls,
        server_id: UUID
    ) -> tuple[Optional[VPNServer], Optional[ServerStatus], dict]:
        """Get server with health status and cached usage."""
        server = await cls.get_server(server_id)
        if not server:
            return None, None, {}

        statuses, cached_usage = await StatusService.get_server_status_data()
        health = StatusService.find_server_status(statuses, server_id)
        usage = cached_usage.get(server_id, {})

        return server, health, usage

    # ========================
    # Region Operations
    # ========================

    @staticmethod
    async def list_regions() -> list[VPNRegion]:
        """Get all regions."""
        response = await ListRegionsUseCase().execute(ListRegionsRequest())
        return response.value.regions

    @staticmethod
    async def get_region(region_id: UUID) -> Optional[VPNRegion]:
        """Get single region by UUID."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"id": str(region_id)}))
        region: VPNRegion | None = await get_region_storage().get_single(spec=spec)
        return region

    @staticmethod
    async def enable_region(region_id: UUID) -> tuple[bool, str]:
        """Enable a region. Returns (success, message)."""
        try:
            await EnableRegionUseCase().execute(EnableRegionRequest(region_id=region_id))
            return True, "Region enabled successfully"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to enable region {region_id}: {e}")
            return False, str(e)

    @staticmethod
    async def disable_region(region_id: UUID) -> tuple[bool, str]:
        """Disable a region. Returns (success, message)."""
        try:
            await DisableRegionUseCase().execute(DisableRegionRequest(region_id=region_id))
            return True, "Region disabled successfully"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to disable region {region_id}: {e}")
            return False, str(e)

    @staticmethod
    async def add_server_to_region(region_id: UUID, server_id: UUID) -> tuple[bool, str]:
        """Add server to region. Returns (success, message)."""
        try:
            await AddServerToRegionUseCase().execute(
                AddServerToRegionRequest(region_id=region_id, server_id=server_id)
            )
            return True, "Server added to region"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to add server {server_id} to region {region_id}: {e}")
            return False, str(e)

    @staticmethod
    async def remove_server_from_region(region_id: UUID, server_id: UUID) -> tuple[bool, str]:
        """Remove server from region. Returns (success, message)."""
        try:
            await RemoveServerFromRegionUseCase().execute(
                RemoveServerFromRegionRequest(region_id=region_id, server_id=server_id)
            )
            return True, "Server removed from region"
        except ApplicationError as e:
            return False, e.message
        except Exception as e:
            logger.error(f"Failed to remove server {server_id} from region {region_id}: {e}")
            return False, str(e)

    @classmethod
    async def get_servers_in_region(cls, region_id: UUID) -> list[VPNServer]:
        """Get full server objects for servers in region."""
        region = await cls.get_region(region_id)
        if not region or not region.servers:
            return []

        spec = AndQueryUnit()
        spec.add(QueryBuilder({
            "uuid": {"$in": [str(sid) for sid in region.servers]},
            "is_deployed": True
        }))
        servers: list[VPNServer] = await get_server_storage().list(spec=spec)
        return servers

    @classmethod
    async def get_available_servers_for_region(cls, region_id: UUID) -> list[VPNServer]:
        """Get servers not already in the region."""
        region = await cls.get_region(region_id)
        if not region:
            return []

        # Get all deployed servers
        all_servers = await cls.list_servers()

        # Filter out servers already in region
        region_server_ids = set(region.servers)
        available = [s for s in all_servers if s.uuid not in region_server_ids]
        return available

    # ========================
    # Traffic Operations
    # ========================

    @classmethod
    async def get_server_traffic(
        cls,
        server_id: UUID,
        period_hours: int = 24
    ) -> Optional[ServerTrafficStats]:
        """Get traffic stats for a specific server."""
        client = cls._get_clickhouse_client()

        query = """
            SELECT
                server_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
              AND server_id = {server_id:UUID}
            GROUP BY server_id
        """

        try:
            result = await asyncio.to_thread(
                lambda: client.query(query, parameters={
                    "hours": period_hours,
                    "server_id": str(server_id)
                })
            )

            if not result.result_rows:
                return ServerTrafficStats(
                    server_id=server_id,
                    domain="",
                    total_uplink=0,
                    total_downlink=0
                )

            row = result.result_rows[0]
            # Get domain from server
            server = await cls.get_server(server_id)
            domain = getattr(server.server, 'domain_name', '') if server else ''

            return ServerTrafficStats(
                server_id=UUID(str(row[0])),
                domain=domain,
                total_uplink=row[1],
                total_downlink=row[2]
            )

        except Exception as e:
            logger.warning(f"Failed to fetch server traffic: {e}")
            return None

    @classmethod
    async def get_region_traffic(
        cls,
        region_id: UUID,
        period_hours: int = 24
    ) -> tuple[int, int]:
        """Get aggregated traffic for all servers in region. Returns (uplink, downlink)."""
        region = await cls.get_region(region_id)
        if not region or not region.servers:
            return 0, 0

        client = cls._get_clickhouse_client()

        query = """
            SELECT
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
              AND server_id IN {server_ids:Array(UUID)}
        """

        try:
            result = await asyncio.to_thread(
                lambda: client.query(query, parameters={
                    "hours": period_hours,
                    "server_ids": [str(sid) for sid in region.servers]
                })
            )

            if not result.result_rows:
                return 0, 0

            row = result.result_rows[0]
            return row[0] or 0, row[1] or 0

        except Exception as e:
            logger.warning(f"Failed to fetch region traffic: {e}")
            return 0, 0

    @classmethod
    async def get_top_users_for_server(
        cls,
        server_id: UUID,
        period_hours: int = 24,
        limit: int = 10
    ) -> list[UserTrafficStats]:
        """Get top users by traffic for a specific server."""
        client = cls._get_clickhouse_client()

        query = """
            SELECT
                duality_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
              AND server_id = {server_id:UUID}
            GROUP BY duality_id
            ORDER BY (total_uplink + total_downlink) DESC
            LIMIT {limit:UInt32}
        """

        try:
            result = await asyncio.to_thread(
                lambda: client.query(query, parameters={
                    "hours": period_hours,
                    "server_id": str(server_id),
                    "limit": limit
                })
            )

            return [
                UserTrafficStats(
                    duality_id=UUID(str(row[0])),
                    total_uplink=row[1],
                    total_downlink=row[2]
                )
                for row in result.result_rows
            ]

        except Exception as e:
            logger.warning(f"Failed to fetch top users for server: {e}")
            return []

    @classmethod
    async def get_top_users_for_region(
        cls,
        region_id: UUID,
        period_hours: int = 24,
        limit: int = 10
    ) -> list[UserTrafficStats]:
        """Get top users by traffic for servers in a region."""
        region = await cls.get_region(region_id)
        if not region or not region.servers:
            return []

        client = cls._get_clickhouse_client()

        query = """
            SELECT
                duality_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
              AND server_id IN {server_ids:Array(UUID)}
            GROUP BY duality_id
            ORDER BY (total_uplink + total_downlink) DESC
            LIMIT {limit:UInt32}
        """

        try:
            result = await asyncio.to_thread(
                lambda: client.query(query, parameters={
                    "hours": period_hours,
                    "server_ids": [str(sid) for sid in region.servers],
                    "limit": limit
                })
            )

            return [
                UserTrafficStats(
                    duality_id=UUID(str(row[0])),
                    total_uplink=row[1],
                    total_downlink=row[2]
                )
                for row in result.result_rows
            ]

        except Exception as e:
            logger.warning(f"Failed to fetch top users for region: {e}")
            return []
