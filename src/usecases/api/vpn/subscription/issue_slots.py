"""Service-wide slots for issuing subscription credentials, in Redis."""
import logging
import uuid
from typing import NamedTuple

from settings import Settings
from usecases.storage.shortcuts import cache_storage

logger = logging.getLogger(__name__)


class Slot(NamedTuple):
    key: str
    token: str


class IssueSlots:
    """
    At most ``SUBSCRIPTION_MAX_CONCURRENT_ISSUES`` slot keys (``SET NX EX`` with a token of their own):
    a slot left by a killed process expires, and a late give-back never frees someone else's.
    """

    KEY = "subscription:issuing"
    SELF_HEAL_SECONDS = 120
    RELEASE_SCRIPT = """
    if redis.call('GET', KEYS[1]) == ARGV[1] then
        return redis.call('DEL', KEYS[1])
    end
    return 0
    """

    @classmethod
    async def take(cls) -> Slot | None:
        """A free slot, now taken; None when all are taken or Redis cannot say (then nothing is issued)."""
        try:
            cache = cache_storage()
            token = uuid.uuid4().hex
            for number in range(Settings.SUBSCRIPTION_MAX_CONCURRENT_ISSUES):
                key = f"{cls.KEY}:{number}"
                if await cache.set(key, token, nx=True, ex=cls.SELF_HEAL_SECONDS):
                    return Slot(key, token)
            return None
        except Exception:  # noqa
            return None

    @classmethod
    async def give_back(cls, slot: Slot) -> None:
        try:
            await cache_storage().eval(cls.RELEASE_SCRIPT, 1, slot.key, slot.token)
        except Exception as e:  # noqa
            # The slot expires on its own after SELF_HEAL_SECONDS.
            logger.warning("subscription: issue slot %s not given back (%s)", slot.key, type(e).__name__)
