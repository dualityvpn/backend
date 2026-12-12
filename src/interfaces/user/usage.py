from pytz import UTC
from uuid import UUID
from datetime import timedelta
from datetime import datetime
from model.cache.user import CachedUser
from tasks.vpn_management.reset_user_usage import ResetUsageEvent, ResetUsageEventPayload
from .base import UserInterface


class UserUsageInterface(UserInterface):
    """
    This interface is used to interact with user traffic usage.
    It provides methods to update, reset, and suspend user traffic usage.
    """

    async def _deferred_reset(
            self,
            when: datetime
    ):
        """
        Will call reset_usage() after `when` datetime.
        """
        # deprecated
        defer_by: timedelta = when - datetime.now(UTC)
        cache: CachedUser = await self.lazy_cached_user()
        when = when.replace(microsecond=0)
        await cache.set_next_reset(next_reset=when)
        recurrent: timedelta = when - datetime.now(UTC)
        await ResetUsageEvent.raise_background(
            event_payload=ResetUsageEventPayload(
                user_id=self.user_id,
                recurrent=recurrent
            ),
            defer_by=defer_by
        )

    async def next_reset(self):
        return await CachedUser.get_next_reset(self.user_id)

    async def set_next_reset(self, when: datetime | None):
        cache: CachedUser = await self.lazy_cached_user()
        await cache.set_next_reset(next_reset=when)

    @classmethod
    async def get_top_users_by_traffic(cls, limit: int = 15) -> list[tuple[UUID, int]]:
        top_users: list[tuple[UUID, int]] = await CachedUser.get_top_users_by_traffic(limit=limit)
        return top_users

    async def update_usage(
            self,
            uplink: int,
            downlink: int,
    ):
        total: int = await CachedUser.update_diff(
            self.user_id,
            diff_uplink=uplink,
            diff_downlink=downlink
        )
        return total

    @classmethod
    async def get_users_reset_due(cls, when: datetime) -> list[UUID]:
        return await CachedUser.get_users_reset_due(when=when)

    async def reset_traffic(self):
        cached_user: CachedUser = await self.lazy_cached_user()
        await cached_user.reset_traffic()

    async def total_used(self) -> int:
        """
        Returns the total amount of traffic used by the user.
        """
        cached_user: CachedUser = await self.lazy_cached_user()
        return cached_user.traffic_data.total

    async def last_seen(self) -> datetime | None:
        """
        Returns the last seen datetime of the user.
        """
        cached_user: CachedUser = await self.lazy_cached_user()
        return cached_user.last_updated