import asyncio
from typing import Sequence
from pydantic import Field
from uuid import UUID
from datetime import datetime, UTC
from ..vpn.usage import TrafficData
from .base import BaseCache
from settings import Settings


class NodeAccessToUserCache(BaseCache):

    @staticmethod
    def cache_key(access_id: UUID) -> str:
        return f"user:node:{access_id}"

    @classmethod
    async def get_duality_id(cls, access_id: UUID) -> UUID | None:
        redis = cls.get_storage()
        if user_id := await redis.get(cls.cache_key(access_id)):
            return UUID(user_id.decode('utf-8'))
        return None

    @classmethod
    async def cache(cls, access_id: UUID, user_id: UUID):
        redis = cls.get_storage()
        await redis.set(cls.cache_key(access_id), str(user_id))


def now() -> datetime:
    return datetime.now(UTC)


class CachedUser(BaseCache):
    # rename to CachedUserTraffic
    user_id: UUID
    traffic_data: TrafficData
    last_updated: datetime = Field(default_factory=now)
    last_reset: datetime = Field(default_factory=now)
    next_reset: datetime | None = Field(default=None)
    is_online: int = 0

    @property
    def cache_key(self) -> str:
        return self.cache_key_by_user_id(self.user_id)

    @classmethod
    def cache_key_by_user_id(cls, user_id: UUID) -> str:
        return f"user:duality:{user_id}"

    @classmethod
    def traffic_set_key(cls) -> str:
        return "traffic:total:users"

    @classmethod
    def next_reset_set_key(cls) -> str:
        return "traffic:next_reset:users"

    async def reset_traffic(self) -> bool:
        script = """
        local user_key = KEYS[1]
        local sorted_set_key_traffic = KEYS[2]
        
        local now = ARGV[1]
        local user_id = ARGV[2]
        
        if redis.call("EXISTS", user_key) == 1 then
            redis.call("HSET", user_key,
                "last_reset", now,
                "last_updated", now,
                "uplink", 0,
                "downlink", 0
            )
            redis.call('ZADD', sorted_set_key_traffic, 0, user_id)
            return 0
        end
        return 1
        """
        self.traffic_data.reset()
        redis = self.get_storage()
        self.last_reset = now()
        zero = await redis.eval(
            script, 2,
            self.cache_key, self.traffic_set_key(),   # noqa
            self.last_reset.timestamp(), str(self.user_id))    # noqa
        return zero == 0

    @classmethod
    async def get_users_exceeding_traffic(cls, threshold: int) -> list[UUID]:
        """
        Returns a list of user UUIDs whose total traffic (uplink + downlink) is strictly greater than the threshold.
        The search is performed using the sorted set with an exclusive lower bound.
        """
        script = """
        local sortedSetKey = KEYS[1]
        local threshold = ARGV[1]
        local min_value = "(" .. threshold
        return redis.call('ZRANGEBYSCORE', sortedSetKey, min_value, '+inf')
        """
        redis = cls.get_storage()
        result = await redis.eval(script, 1, cls.traffic_set_key(), threshold)  # noqa
        user_ids = []
        for uid in result:
            uid_str = uid.decode() if isinstance(uid, bytes) else uid
            user_ids.append(UUID(uid_str))
        return user_ids

    @classmethod
    async def get_top_users_by_traffic(
        cls, *, limit: int = 15
    ) -> list[tuple[UUID, int]]:
        """
        Returns a list of tuples containing user UUIDs and their total traffic (uplink + downlink) in descending order.
        The list is limited to the specified number of users (default is 15).
        """
        if limit <= 0:
            return []

        redis = cls.get_storage()
        rows: Sequence[tuple[bytes, float]] = await redis.zrevrange(
            cls.traffic_set_key(), 0, limit - 1, withscores=True
        )

        top: list[tuple[UUID, int]] = []
        for uid_bytes, score in rows:
            uid_str = uid_bytes.decode() if isinstance(uid_bytes, bytes) else uid_bytes
            uuid, score = UUID(uid_str), int(score)
            if uuid == UUID(Settings.SYSTEM_USER_UUID):
                # Skip system user
                continue
            top.append((uuid, score))
        return top

    @classmethod
    async def get(cls, user_id: UUID) -> "CachedUser":
        _default = CachedUser(
            user_id=user_id,
            traffic_data=TrafficData.empty(),
        )
        redis = cls.get_storage()
        if user := await redis.hgetall(_default.cache_key):
            return cls.deserialize(user_id, user)
        return _default

    @classmethod
    def deserialize(cls, user_id: UUID, raw_data: dict):
        user = {k.decode(): v.decode() for k, v in raw_data.items()}
        user["user_id"] = user_id
        traffic_data = dict(
            uplink=user.pop("uplink", 0),
            downlink=user.pop("downlink", 0)
        )
        user["traffic_data"] = traffic_data
        if not user.get("last_reset"):
            user["last_reset"] = now()
        if not user.get("last_updated"):
            user["last_updated"] = now()
        if next_reset := user.get("next_reset"):
            user["next_reset"] = datetime.fromtimestamp(int(next_reset), tz=UTC)
        return cls.model_validate(user)

    async def update(self):
        script = """
        local user_key = KEYS[1]
        local sorted_set_key_traffic = KEYS[2]
        
        local uplink_total = tonumber(ARGV[1])
        local downlink_total = tonumber(ARGV[2])
        local uplink_increment = tonumber(ARGV[3])
        local downlink_increment = tonumber(ARGV[4])
        local is_online = ARGV[5]
        local now = ARGV[6]
        local reset = ARGV[7]
        local user_id = ARGV[8]

        if redis.call("EXISTS", user_key) == 0 then
            redis.call("HMSET", user_key,
                "uplink", uplink_total,
                "downlink", downlink_total,
                "last_updated", now,
                "last_reset", reset,
                "is_online", is_online
            )
        else
            local uplink_total = redis.call("HINCRBY", user_key, "uplink", uplink_increment)
            local downlink_total = redis.call("HINCRBY", user_key, "downlink", downlink_increment)
            redis.call("HSET", user_key,
                "is_online", is_online,
                "last_updated", now
            )
        local total = uplink_total + downlink_total
        redis.call('ZADD', sorted_set_key_traffic, total, user_id)
        end
        """
        redis = self.get_storage()
        await redis.eval(
            script, 2,
            self.cache_key, self.traffic_set_key(),
            self.traffic_data.uplink,
            self.traffic_data.downlink,
            self.traffic_data.diff_uplink,
            self.traffic_data.diff_downlink,
            self.is_online,
            self.last_updated.timestamp(),
            self.last_reset.timestamp(),
            str(self.user_id)
        )

    @classmethod
    async def update_diff(
            cls,
            user_id: UUID,
            diff_uplink: int,
            diff_downlink: int
    ) -> int:
        script = """
        local user_key = KEYS[1]
        local sorted_set_key_traffic = KEYS[2]

        local uplink_increment = tonumber(ARGV[1])
        local downlink_increment = tonumber(ARGV[2])
        local now = ARGV[3]
        local user_id = ARGV[4]

        local uplink_total = redis.call("HINCRBY", user_key, "uplink", uplink_increment)
        local downlink_total = redis.call("HINCRBY", user_key, "downlink", downlink_increment)
        redis.call("HSET", user_key,
            "last_updated", now
        )
        local total = uplink_total + downlink_total
        redis.call('ZADD', sorted_set_key_traffic, total, user_id)
        return total
        """
        redis = cls.get_storage()
        total = await redis.eval(
            script, 2,
            cls.cache_key_by_user_id(user_id), cls.traffic_set_key(),
            diff_uplink,
            diff_downlink,
            now().timestamp(),
            str(user_id)
        )
        return total

    async def remove_next_reset(self):
        redis = self.get_storage()
        await asyncio.gather(
            redis.hdel(self.cache_key, "next_reset"),
            redis.zrem(self.next_reset_set_key(), str(self.user_id)),
        )
        self.next_reset = None

    async def set_next_reset(self, next_reset: datetime | None):
        redis = self.get_storage()
        self.next_reset = next_reset

        if next_reset is None:
            await self.remove_next_reset()
            return

        if next_reset.tzinfo is None:
            raise ValueError("'next_reset' must be timezone‑aware (UTC)")

        score: int = int(next_reset.timestamp())
        await asyncio.gather(
            redis.hset(self.cache_key, "next_reset", str(score)),
            redis.zadd(self.next_reset_set_key(), {str(self.user_id): score}),
        )

    @classmethod
    async def get_users_reset_due(cls, when: datetime) -> list[UUID]:
        script = """
        local sortedSetKey = KEYS[1]
        local threshold = ARGV[1]
        local min_value = "(" .. threshold
        return redis.call("ZRANGEBYSCORE", KEYS[1], "-inf", ARGV[1])
        """
        if when.tzinfo is None:
            raise ValueError("'when' must be timezone‑aware (UTC)")

        threshold = when.timestamp()

        redis = cls.get_storage()
        result = await redis.eval(script, 1, cls.next_reset_set_key(), threshold)  # noqa
        user_ids = []
        for uid in result:
            uid_str = uid.decode() if isinstance(uid, bytes) else uid
            user_ids.append(UUID(uid_str))
        return user_ids

    @classmethod
    async def get_next_reset(cls, user_id: UUID) -> datetime | None:
        redis = cls.get_storage()
        key = cls.cache_key_by_user_id(user_id)
        value = await redis.hget(key, "next_reset")
        if value:
            try:
                ts = int(value.decode() if isinstance(value, bytes) else value)
                return datetime.fromtimestamp(ts, tz=UTC)
            except Exception:
                return None
        return None

