import json
from uuid import UUID
from typing import Dict
from adapters.status import get_status_service
from model.vpn.status import ServerStatus
from usecases.storage.shortcuts import cache_storage


class StatusService:
    """Service for fetching and managing server status information."""
    
    @staticmethod
    async def fetch_server_statuses() -> list[ServerStatus]:
        """Fetch current server statuses from the status service."""
        return await get_status_service().server_statuses()
    
    @staticmethod
    async def fetch_cached_usage() -> dict[UUID, dict]:
        """Fetch cached usage data from Redis."""
        cached_usage: dict[UUID, dict] = dict()
        key = f"usage:VPNProtocol.xray_duality:*"
        redis = await cache_storage()
        keys = [k async for k in redis.scan_iter(match=key)]
        
        if not keys:
            return cached_usage
            
        values = await redis.mget(*keys)
        for value in values:
            server_info = json.loads(value)
            cached_usage[UUID(server_info["server_id"])] = json.loads(value)
        
        return cached_usage
    
    @staticmethod
    async def get_server_status_data() -> tuple[list[ServerStatus], dict[UUID, dict]]:
        """Get both server statuses and cached usage data."""
        statuses = await StatusService.fetch_server_statuses()
        cached_usage = await StatusService.fetch_cached_usage()
        return statuses, cached_usage
    
    @staticmethod
    def find_server_status(statuses: list[ServerStatus], server_id: UUID) -> ServerStatus | None:
        """Find a specific server status by server_id."""
        for status in statuses:
            if status.server_id == server_id:
                return status
        return None