import secrets
from datetime import timedelta
from typing import ClassVar, Self
from uuid import UUID

from pydantic import BaseModel, Field
from redis.asyncio import Redis


class PendingConfirmation(BaseModel):
    """What a confirmation link applies once it is used. Kept in Redis until then.

    An account has one pending confirmation of a kind: a new one replaces the previous,
    whose link stops working. A link works once.
    """

    KIND: ClassVar[str]
    TOKEN_LENGTH: ClassVar[int] = 32

    user_id: UUID = Field(description="User UUID")

    @classmethod
    def cache_key(cls, confirmation_token: str) -> str:
        return f"{cls.KIND}:{confirmation_token}"

    @classmethod
    def account_key(cls, user_id: UUID) -> str:
        """Holds the token of the account's one pending confirmation of this kind."""
        return f"{cls.KIND}Of:{user_id}"

    async def replace_pending(self, cache: Redis, ttl: timedelta) -> str:
        """Store this under a new token and give the token; the account's previous one stops working."""
        account_key: str = self.account_key(self.user_id)
        previous_token: bytes | None = await cache.get(account_key)
        if previous_token:
            await cache.delete(self.cache_key(previous_token.decode("utf-8")))

        confirmation_token: str = secrets.token_urlsafe(self.TOKEN_LENGTH)
        await cache.set(self.cache_key(confirmation_token), self.model_dump_json(), ex=ttl)
        await cache.set(account_key, confirmation_token, ex=ttl)
        return confirmation_token

    @classmethod
    async def take(cls, cache: Redis, confirmation_token: str) -> Self | None:
        """Read and delete in one transaction: two uses of a link cannot both apply it."""
        key: str = cls.cache_key(confirmation_token)
        pipe = cache.pipeline(transaction=True)
        pipe.get(key)
        pipe.delete(key)
        data, _ = await pipe.execute()
        return cls.model_validate_json(data) if data else None
