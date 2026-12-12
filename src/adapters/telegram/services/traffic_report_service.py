import asyncio
import logging
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import clickhouse_connect

from settings import Settings
from model.vpn.server import VPNServer
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder


logger = logging.getLogger(__name__)


@dataclass
class ServerInfo:
    """Server metadata for report generation."""
    domain: str
    is_bridge: bool = False


@dataclass
class ServerTrafficStats:
    """Traffic statistics for a single server."""
    server_id: UUID
    domain: str
    total_uplink: int
    total_downlink: int
    is_bridge: bool = False

    @property
    def total_traffic(self) -> int:
        return self.total_uplink + self.total_downlink


@dataclass
class UserTrafficStats:
    """Traffic statistics for a single user."""
    duality_id: UUID
    total_uplink: int
    total_downlink: int

    @property
    def total_traffic(self) -> int:
        return self.total_uplink + self.total_downlink


@dataclass
class TrafficReport:
    """Complete traffic report for a time period."""
    period_label: str
    period_hours: int
    server_stats: list[ServerTrafficStats]
    top_users: list[UserTrafficStats]
    total_uplink: int
    total_downlink: int
    bridge_uplink: int = 0
    bridge_downlink: int = 0

    @property
    def total_traffic(self) -> int:
        """Total non-bridge traffic."""
        return self.total_uplink + self.total_downlink

    @property
    def bridge_traffic(self) -> int:
        """Total bridge traffic (not counted towards limits)."""
        return self.bridge_uplink + self.bridge_downlink


@dataclass
class UserTrafficReport:
    """Traffic report for a specific user."""
    user_uuid: UUID
    period_label: str
    period_hours: int
    server_stats: list[ServerTrafficStats]
    total_uplink: int
    total_downlink: int
    bridge_uplink: int = 0
    bridge_downlink: int = 0

    @property
    def total_traffic(self) -> int:
        """Total non-bridge traffic."""
        return self.total_uplink + self.total_downlink

    @property
    def bridge_traffic(self) -> int:
        """Total bridge traffic (not counted towards limits)."""
        return self.bridge_uplink + self.bridge_downlink


class TrafficReportService:
    """Service for querying traffic data from ClickHouse."""

    _client = None

    @classmethod
    def _get_client(cls):
        """Get or create ClickHouse client (lazy initialization)."""
        if cls._client is None:
            cls._client = clickhouse_connect.get_client(
                **Settings.CLICKHOUSE_DATABASE,
                database='staging' if Settings.ENVIRONMENT != "production" else "production",
            )
        return cls._client

    @classmethod
    async def get_traffic_report(
        cls,
        period_hours: int,
        period_label: str
    ) -> Optional[TrafficReport]:
        """
        Fetch traffic report for the specified time period.

        Args:
            period_hours: Number of hours to look back
            period_label: Human-readable label (e.g., "1h", "3d")

        Returns:
            TrafficReport with server and user statistics, or None on error
        """
        client = cls._get_client()

        server_query = """
            SELECT
                server_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
            GROUP BY server_id
            ORDER BY (total_uplink + total_downlink) DESC
        """

        user_query = """
            SELECT
                duality_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
            GROUP BY duality_id
            ORDER BY (total_uplink + total_downlink) DESC
            LIMIT 50
        """

        try:
            server_result = await asyncio.to_thread(
                lambda: client.query(server_query, parameters={"hours": period_hours})
            )
            user_result = await asyncio.to_thread(
                lambda: client.query(user_query, parameters={"hours": period_hours})
            )

            # Fetch server info (domains + bridge status) from MongoDB
            server_ids = [UUID(str(row[0])) for row in server_result.result_rows]
            server_info_map = await cls._get_server_info(server_ids)

            server_stats = []
            total_uplink = 0
            total_downlink = 0
            bridge_uplink = 0
            bridge_downlink = 0

            for row in server_result.result_rows:
                server_id = UUID(str(row[0]))
                info = server_info_map.get(server_id, ServerInfo(domain="unknown", is_bridge=False))

                stat = ServerTrafficStats(
                    server_id=server_id,
                    domain=info.domain,
                    total_uplink=row[1],
                    total_downlink=row[2],
                    is_bridge=info.is_bridge
                )
                server_stats.append(stat)

                # Separate bridge traffic from regular traffic
                if info.is_bridge:
                    bridge_uplink += row[1]
                    bridge_downlink += row[2]
                else:
                    total_uplink += row[1]
                    total_downlink += row[2]

            top_users = [
                UserTrafficStats(
                    duality_id=UUID(str(row[0])),
                    total_uplink=row[1],
                    total_downlink=row[2]
                )
                for row in user_result.result_rows
            ]

            return TrafficReport(
                period_label=period_label,
                period_hours=period_hours,
                server_stats=server_stats,
                top_users=top_users,
                total_uplink=total_uplink,
                total_downlink=total_downlink,
                bridge_uplink=bridge_uplink,
                bridge_downlink=bridge_downlink
            )

        except Exception as e:
            logger.warning(f"Failed to fetch traffic report: {e}")
            return None

    @classmethod
    async def get_user_traffic_report(
        cls,
        user_uuid: UUID,
        period_hours: int,
        period_label: str
    ) -> Optional[UserTrafficReport]:
        """
        Fetch traffic report for a specific user.

        Args:
            user_uuid: UUID of the user
            period_hours: Number of hours to look back
            period_label: Human-readable label (e.g., "1h", "3d")

        Returns:
            UserTrafficReport with server statistics, or None on error
        """
        client = cls._get_client()

        query = """
            SELECT
                server_id,
                sum(uplink) as total_uplink,
                sum(downlink) as total_downlink
            FROM traffic_events
            WHERE created_at >= now() - INTERVAL {hours:UInt32} HOUR
              AND duality_id = {user_uuid:UUID}
            GROUP BY server_id
            ORDER BY (total_uplink + total_downlink) DESC
        """

        try:
            result = await asyncio.to_thread(
                lambda: client.query(query, parameters={
                    "hours": period_hours,
                    "user_uuid": str(user_uuid)
                })
            )

            server_ids = [UUID(str(row[0])) for row in result.result_rows]
            server_info_map = await cls._get_server_info(server_ids)

            server_stats = []
            total_uplink = 0
            total_downlink = 0
            bridge_uplink = 0
            bridge_downlink = 0

            for row in result.result_rows:
                server_id = UUID(str(row[0]))
                info = server_info_map.get(server_id, ServerInfo(domain="unknown", is_bridge=False))

                stat = ServerTrafficStats(
                    server_id=server_id,
                    domain=info.domain,
                    total_uplink=row[1],
                    total_downlink=row[2],
                    is_bridge=info.is_bridge
                )
                server_stats.append(stat)

                # Separate bridge traffic from regular traffic
                if info.is_bridge:
                    bridge_uplink += row[1]
                    bridge_downlink += row[2]
                else:
                    total_uplink += row[1]
                    total_downlink += row[2]

            return UserTrafficReport(
                user_uuid=user_uuid,
                period_label=period_label,
                period_hours=period_hours,
                server_stats=server_stats,
                total_uplink=total_uplink,
                total_downlink=total_downlink,
                bridge_uplink=bridge_uplink,
                bridge_downlink=bridge_downlink
            )

        except Exception as e:
            logger.warning(f"Failed to fetch user traffic report: {e}")
            return None

    @classmethod
    async def _get_server_info(cls, server_ids: list[UUID]) -> dict[UUID, ServerInfo]:
        """Fetch server info (domain and bridge status) from MongoDB."""
        if not server_ids:
            return {}

        try:
            q = AndQueryUnit()
            q.add(QueryBuilder({"uuid": {"$in": [str(sid) for sid in server_ids]}}))
            servers: list[VPNServer] = await get_server_storage().list(q)

            info_map = {}
            for server in servers:
                domain = getattr(server.server, 'domain_name', None) or "unknown"
                info_map[server.uuid] = ServerInfo(
                    domain=domain,
                    is_bridge=server.is_bridge
                )
            return info_map
        except Exception as e:
            logger.warning(f"Failed to fetch server info: {e}")
            return {}
