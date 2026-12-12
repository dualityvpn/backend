import logging

from pydantic import BaseModel, Field
import json
from uuid import UUID
from model.vpn.access import VPNAUserAccess, POOL_SENTINEL_UUID
from model.vpn.server import VPNServer
from model.vpn.usage import ServerUsage, NetworkUsage
from model.cache.user import NodeAccessToUserCache
from sdk.retry.executor import BaseRetryError
from usecases.storage.shortcuts import get_vpn_access_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.repository.mongo import MongoRepository
from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter, GetStatsException
from usecases.storage.shortcuts import cache_storage, redis_stream
from sdk.storage import get_db_gateway
from settings import Settings


logger = logging.getLogger("traffic_monitor")

ALIENS_SET_KEY = "usage:aliens"


class TrafficDataPayload(BaseModel):
    diff_uplink: int = Field(0, description="TX diff since last time")
    diff_downlink: int = Field(0, description="RX diff since last time")


class TrafficDataStream(BaseModel):
    duality_user: UUID
    server_id: UUID
    payload: TrafficDataPayload
    is_bridge: bool = False

    def to_dict(self):
        return dict(
            duality_user=str(self.duality_user),
            payload=self.payload.model_dump(),
            is_bridge=self.is_bridge
        )


class DualityXrayNodeMonitor:

    STREAM_NAME = "traffic:stream"

    EXPIRATION: int = 60 * 60 * 24 * 7

    def __init__(self, server: VPNServer):
        self.adapter = VPNXRAYDualityAdapter(server=server)
        self.storage = get_db_gateway(**Settings.REDIS_DATABASE)

        self.access_to_user_map: dict[UUID, UUID] = dict()

    def signature(self) -> str:
        server: VPNServer = self.adapter.server
        return f"usage:{server.protocol}:{server.country_code}:{server.uuid}"

    async def do_work(self):
        existing: ServerUsage = await self.get()
        try:
            new: NetworkUsage = await self.adapter.get_traffic_stats()
        except (GetStatsException, BaseRetryError):
            return

        existing.update_usage(new)
        try:
            await self.cache_accesses(existing.usage)
        except Exception as e:
            logger.warning(
                "[scraper:%s] cache_accesses failed: %s; proceeding with partial map",
                self.adapter.server.uuid, e
            )
        await self.ack_users(existing.usage)

        await self.save(existing)

    async def cache_accesses(self, usage: NetworkUsage):
        access_ids: list[UUID] = list(usage.users.keys())
        if not access_ids:
            return

        redis = cache_storage()

        # Phase 1: batched Redis lookups (aliens membership + cached user-id mapping).
        pipe = redis.pipeline()
        for aid in access_ids:
            pipe.sismember(ALIENS_SET_KEY, str(aid))
        for aid in access_ids:
            pipe.get(NodeAccessToUserCache.cache_key(aid))
        results = await pipe.execute()

        n = len(access_ids)
        alien_flags, cached_values = results[:n], results[n:]

        unknown_ids: list[UUID] = []
        for aid, is_alien, cached in zip(access_ids, alien_flags, cached_values):
            if is_alien:
                continue
            if cached:
                self.access_to_user_map[aid] = UUID(cached.decode("utf-8"))
                continue
            unknown_ids.append(aid)

        if not unknown_ids:
            return

        # Phase 2: single bulk Mongo lookup. server.settings.user_id is a UNIQUE index,
        # server_id filter stays as a defensive check against cross-server access leakage.
        storage: MongoRepository = get_vpn_access_storage()
        q = AndQueryUnit()
        q.add(QueryBuilder({"server_id": str(self.adapter.server.uuid)}))
        q.add(QueryBuilder({"server.settings.user_id": {"$in": [str(aid) for aid in unknown_ids]}}))
        found: list[VPNAUserAccess] = await storage.list(q)

        found_map: dict[UUID, VPNAUserAccess] = {
            access.server.settings.user_id: access for access in found
        }

        # Phase 3: batched Redis writes for newly-classified accesses.
        write_pipe = redis.pipeline()
        has_writes = False
        for aid in unknown_ids:
            access = found_map.get(aid)
            # Not found, or pooled (sentinel) - mark alien so we never look it up again.
            if access is None or access.user_id == POOL_SENTINEL_UUID:
                write_pipe.sadd(ALIENS_SET_KEY, str(aid))
                has_writes = True
                continue
            write_pipe.set(NodeAccessToUserCache.cache_key(aid), str(access.user_id))
            self.access_to_user_map[aid] = access.user_id
            has_writes = True

        if has_writes:
            await write_pipe.execute()

    async def ack_users(self, server_usage: NetworkUsage):
        stream = redis_stream()
        for access_id, traffic_usage in server_usage.users.items():
            duality_id: UUID | None = self.access_to_user_map.get(access_id)
            if not duality_id:
                continue

            stream_piece: TrafficDataStream = TrafficDataStream(
                duality_user=duality_id,
                server_id=self.adapter.server.uuid,
                payload=TrafficDataPayload(
                    diff_uplink=traffic_usage.diff_uplink,
                    diff_downlink=traffic_usage.diff_downlink,
                ),
                is_bridge=self.adapter.server.is_bridge
            )

            if any((traffic_usage.diff_downlink, traffic_usage.diff_uplink)):
                await stream.xadd(
                    self.STREAM_NAME,
                    {"data": stream_piece.json()},
                    approximate=True, maxlen=20000
                )

    async def get(self) -> ServerUsage:
        key: str = self.signature()
        if existing := await self.storage.get(key):
            return ServerUsage.model_validate(json.loads(existing))
        return ServerUsage.create(server_id=self.adapter.server.uuid)

    async def save(self, usage: ServerUsage):
        key: str = self.signature()
        await self.storage.set(key, usage.model_dump_json(indent=2), ex=self.EXPIRATION)
