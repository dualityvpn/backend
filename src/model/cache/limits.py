from typing import Self
from uuid import UUID
from .base import BaseCache
from logging import getLogger

logger = getLogger("UserLimit")


class UserLimit(BaseCache):
    user_id: UUID
    limit: int

    @classmethod
    async def set_new_limit(cls, user_id: UUID, new_limit: int):
        """
        Set a new limit for the user.
        This operation will overwrite the existing limit value in Redis.
        """
        redis = cls.get_storage()
        cache_key = cls.cache_key_by_user_id(user_id)
        lua_script = """
        redis.call('HSET', KEYS[1], 'limit', ARGV[1])
        return ARGV[1]
        """
        await redis.eval(lua_script, 1, cache_key, int(new_limit))
        logger.info(f"limits: new limit set", extra={"user_id": str(user_id)})

    async def extend_limit(self, package_size: int) -> int:
        """
        Increment the current limit by package_size.
        This operation is atomic and avoids race conditions using Lua script.
        """
        package_size = int(package_size)
        redis = self.get_storage()
        extended = await redis.hsetnx(self.cache_key, "limit", package_size)
        if extended:
            return package_size
        new_val = await redis.hincrby(self.cache_key, "limit", package_size)
        logger.info(f"limits: limit extended", extra={"user_id": str(self.user_id)})
        return new_val

    @property
    def cache_key(self) -> str:
        return self.cache_key_by_user_id(self.user_id)

    @classmethod
    def cache_key_by_user_id(cls, user_id: UUID) -> str:
        return f"user:limit:{user_id}"

    @classmethod
    def deserialize(cls, raw_data: dict, user_id) -> Self:
        user = {k.decode(): v.decode() for k, v in raw_data.items()}
        user["user_id"] = user_id
        return cls.model_validate(user)

    @classmethod
    async def get(cls, user_id: UUID) -> Self | None:
        redis = cls.get_storage()
        if user := await redis.hgetall(cls.cache_key_by_user_id(user_id)):
            return cls.deserialize(user, user_id)
        return None

    @classmethod
    async def remove(cls, user_id: UUID):
        redis = cls.get_storage()
        await redis.delete(cls.cache_key_by_user_id(user_id))
        logger.info("limits: removed", extra={"user_id": str(user_id)})

    @classmethod
    async def set_package_id(cls, user_id: UUID, package_id: str):
        redis = cls.get_storage()
        cache_key = cls.cache_key_by_user_id(user_id)
        await redis.hset(cache_key, 'package_id', package_id)
        logger.info(f"limits: package set {package_id}", extra={"user_id": str(user_id)})

    @classmethod
    async def get_package_id(cls, user_id: UUID) -> str | None:
        redis = cls.get_storage()
        cache_key = cls.cache_key_by_user_id(user_id)
        result = await redis.hget(cache_key, 'package_id')
        return result.decode() if result else None

    @classmethod
    async def remove_package_id(cls, user_id: UUID):
        redis = cls.get_storage()
        cache_key = cls.cache_key_by_user_id(user_id)
        await redis.hdel(cache_key, 'package_id')

