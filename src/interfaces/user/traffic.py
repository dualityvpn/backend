import asyncio
import logging
from typing import Awaitable
from pytz import UTC
import json
from datetime import datetime
from model.traffic.package import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from model.traffic.package_code import package_code
from model.repr.data import convert_size_readable
from adapters.notifications.apple_adapter import AppleNotificationsAdapter
from adapters.notifications.models import SilentPushNotification, SilentPushEventType
from usecases.api.admin.users.ban import BanUserRequest, BanReason, BanUserUseCase
from model.account import UserAccount
from model.account.account import ProfileTier
from settings import Settings
from .limit import UserLimitInterface
from .usage import UserUsageInterface


logger = logging.getLogger(__name__)


class UserTrafficInterface(
    UserLimitInterface,
    UserUsageInterface
):

    async def add_package(
            self,
            package: DataPackage,
            as_new: bool = False,
            override_lifetime: bool = False,
    ) -> None:
        """
        Add a data package to the user.
        If `as_new` is True, it will set the limit to the package capacity.

        A LIFETIME user has unlimited traffic: a finite package would cap it, so it
        is not applied, and a finite limit they still hold is removed. Only an
        explicit admin action passes `override_lifetime`.
        """
        if (
                package is not None
                and not package.is_unlimited()
                and not override_lifetime
                and await self._is_lifetime_user()
        ):
            logger.warning("data package ignored: user has LIFETIME: user_id=%s", self.user_id)
            await self._restore_lifetime_unlimited()
            return
        # Unlimited packages (active paid subscriptions) never store a finite
        # cap: route them through set_unlimited() so UserLimit.exceeded() can
        # never trigger the "You exceeded your traffic limit" suspension.
        if package is not None and package.is_unlimited():
            await self.set_unlimited()
            await self.send_telegram(
                f"data package: SET AS UNLIMITED\n"
                f"{package.readable()}\n"
                f"{self.user_id}"
            )
            return
        if not as_new and await self.is_suspended():
            as_new = True
        total_used: int = await self.total_used()
        await self._unsuspend()
        if as_new:
            await self.set_limit(package=package)
            await self.reset_traffic()
        else:
            await self.extend_limit(package)

        when: datetime | None = datetime.now(UTC) + package.time_to_live if (package and package.time_to_live) else None
        await self.set_next_reset(when)

        current_limit: int | None = await self.current_limit()
        await self.notify_user(subject=SilentPushEventType.LIMIT_UPDATED)
        await self.send_telegram(
            f"data package: {'EXTENDED' if not as_new else 'SET AS NEW'}\n"
            f"{package.readable()}\n"
            f"current limit is: {convert_size_readable(current_limit)}\n"
            f"total used: {convert_size_readable(total_used)}\n"
            f"{self.user_id}"
        )

    async def suspend(self, until: datetime | None = None, check_fallback: bool = False):
        """
        Blocks all connections for the user and sets a suspension flag in the cache.
        reset will be called automatically after
        the suspension period ends if `until` is provided.
        """
        exat: int = int(until.timestamp()) if until else None
        current_package: DataPackage = await self.current_package()
        if check_fallback and current_package.should_fallback():
            fallback_package: DataPackage = package_factory(current_package.fallback_to)
            await self.add_package(fallback_package, as_new=False)
            
            # Handle tier conversion after fallback
            user_account = await self.lazy_user_account()
            new_tier = self.determine_fallback_tier(user_account)
            new_access_level_id = user_account.tier.access_level_id if new_tier != ProfileTier.FREE else None

            # Only update tier if it's different from current tier
            if new_tier != user_account.tier.tier:
                # Use lazy import to avoid circular dependency
                from usecases.api.subscription.adapty_v2.handlers.tier_handler import TierHandler
                await TierHandler.set_user_tier(
                    user=user_account,
                    tier=new_tier,
                    active_until=user_account.tier.active_until,
                    access_level_id=new_access_level_id
                )
                await self.send_telegram(
                    f"fallback: tier converted from {user_account.tier.tier.name} to {new_tier.name}\n"
                    f"package fallback: {current_package.id.name} -> {fallback_package.id.name}\n"
                    f"{self.user_id}"
                )
            
            return
        await self._suspend(exat)
        if until:
            when: datetime = until
            await self.set_next_reset(when)
        suspend_response = await BanUserUseCase().execute(
            request=BanUserRequest(
                user_id=self.user_id,
                reason=BanReason.TRAFFIC_LIMIT,
                send_mail=False
            )
        )
        next_reset: datetime | None = await self.next_reset()
        await self.notify_user(subject=SilentPushEventType.USAGE_SUSPENDED)
        await self.notify_telegram_suspended(until=next_reset)
        await self.send_telegram(
            f"limits: usage suspended\n{self.user_id},\n"
            f"until: {next_reset.isoformat() if next_reset else 'forever'}\n"
            f"success: {suspend_response.value.success if bool(suspend_response) else 'unknown'}\n"
            f"error: {suspend_response.get_error() if not bool(suspend_response) else 'none'}"
        )

    async def process_scheduled_reset(self):
        # A LIFETIME user holding a finite package (an admin assignment, or a limit
        # from before the grant) gets unlimited traffic back; the reset must not
        # leave them on a finite limit that is never renewed.
        if await self._is_lifetime_user():
            await self._restore_lifetime_unlimited()
            return
        current_package: DataPackage = await self.current_package()
        default_package = package_factory(PackageID.DEFAULT)
        if not current_package and Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
            await self.add_package(default_package, as_new=True)
            return
        if current_package.id == default_package.id and not Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
            await self.set_unlimited()
            await self.reset_traffic()
            return
        if current_package.is_recurrent():
            await self.add_package(current_package, as_new=True)
            return

        # Active subscription = unlimited traffic. This is hit by legacy users that still
        # carry a limited recurrent package; new subscribers get unlimited at activation
        # time and have next_reset=None, so this branch is a no-op for them.
        user_account = await self.lazy_user_account()
        if user_account and user_account.tier.tier == ProfileTier.SUBSCRIPTION:
            if user_account.tier.active_until and user_account.tier.active_until > datetime.now(UTC):
                await self.set_unlimited()
                return

        if Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
            await self.add_package(default_package, as_new=True)
            return

    async def unsuspend(self):
        await self._unsuspend()

    async def _is_lifetime_user(self) -> bool:
        """LIFETIME check for the traffic guard; an unknown user is not LIFETIME."""
        try:
            return (await self.lazy_user_account()).tier.is_life_time
        except Exception:   # noqa
            return False

    async def _restore_lifetime_unlimited(self) -> None:
        """Remove a finite limit (and the suspension it caused) from a LIFETIME user."""
        if await self.current_limit() is None and not await self.is_suspended():
            return
        logger.warning("unlimited traffic restored: user has LIFETIME: user_id=%s", self.user_id)
        await self.set_unlimited()

    async def set_unlimited(self) -> None:
        """
        Reset all user traffic data, including limits and usage.
        This is a complete reset of the user's traffic state.
        Also serves as unlimited traffic setting.
        """
        await asyncio.gather(
            self.reset_traffic(),
            self.remove_limit(),
            self.set_next_reset(None),
            self.notify_user(subject=SilentPushEventType.LIMIT_UPDATED)
        )
        await self.send_telegram(f"limits: traffic limit removed\n{self.user_id}")

    async def info(self) -> str:
        account, current_limit, is_suspended, next_reset, total_used, last_seen = await asyncio.gather(*[
            self.lazy_user_account(),
            self.current_limit(),
            self.is_suspended(),
            self.next_reset(),
            self.total_used(),
            self.last_seen()
        ])
        stats = dict(
            email=account.email,
            is_suspended=is_suspended,
            payment_tier=dict(
                is_premium=account.tier.is_premium,
                is_lifetime=account.tier.is_life_time,
                is_limited_traffic=account.tier.limited_traffic,
                tier=account.tier.tier.name,
                access_level_id=account.tier.access_level_id,
                active_until=account.tier.active_until.isoformat() if account.tier.active_until else None
            ),
            traffic=dict(
                current_limit=convert_size_readable(current_limit) if current_limit else None,
                current_limit_bytes=current_limit,
                total_used=convert_size_readable(total_used) if total_used else None,
                package_id=package_code((await self.current_package()).id),
                next_reset=next_reset.isoformat() if next_reset else None,
                last_seen=last_seen.isoformat() if last_seen else None
            )
        )
        formatted = json.dumps(stats, indent=2, ensure_ascii=False)
        return formatted

    async def notify_user(self, subject: SilentPushEventType) -> bool:
        try:
            await self._notify_user(subject=subject)
            return True
        except Exception:   # noqa
            return False

    async def notify_telegram_suspended(self, until: datetime | None) -> bool:
        """Tell an account with a Telegram identity that its traffic ran out. Never raises."""
        try:
            from adapters.notifications.telegram_messages import TelegramNotice, local_date
            from usecases.api.telegram_bot.notices import tell
            user: UserAccount = await self.lazy_user_account()
            if until is None:
                return await tell(user, TelegramNotice.TRAFFIC_SUSPENDED, buttons=True)
            return await tell(user, TelegramNotice.TRAFFIC_SUSPENDED_UNTIL, buttons=True,
                              until=local_date(until, user.language_code))
        except Exception as e:   # noqa
            logger.warning("telegram suspension notice failed (%s): user_id=%s", type(e).__name__, self.user_id)
            return False

    async def _notify_user(self, subject: SilentPushEventType):
        user: UserAccount = await self.lazy_user_account()
        if not user:
            raise RuntimeError("Unknown user to notify")
        a: AppleNotificationsAdapter = AppleNotificationsAdapter(**Settings.APNS)
        push_batch: list[Awaitable] = list()
        for device in user.devices:
            if device.is_apple():
                push_batch.append(
                    a.send_silent(SilentPushNotification(device_id=device.device_id, event_type=subject))
                )
        if not push_batch:
            return
        await asyncio.gather(*push_batch, return_exceptions=True)

    @staticmethod
    def _resolve_subscription_package(access_level_id: str | None) -> DataPackage | None:
        """Resolve the appropriate data package for an active subscription."""
        mapping = {
            "basic": PackageID.RECCURENT_BASIC,
            "premium": PackageID.RECURRENT_MEDIUM,
        }
        package_id = mapping.get(access_level_id)
        if package_id:
            return package_factory(package_id)
        return None

    @classmethod
    def determine_fallback_tier(cls, user: UserAccount) -> ProfileTier:
        """
        Determine the appropriate tier after a package fallback.
        
        When a user's package falls back (e.g., from RECURRENT_MEDIUM to GRACE_PERIOD),
        we need to determine if they should remain as CONSUMABLE_ACTIVE, become FREE,
        or become SUBSCRIPTION based on their active_until status.
        
        Args:
            user: The user account
            
        Returns:
            The appropriate tier for the user after fallback
        """
        # If user is lifetime, they stay lifetime
        if user.tier.tier == ProfileTier.LIFETIME:
            return ProfileTier.LIFETIME
        
        # If user has active_until set and it's in the future, they have a subscription
        if user.tier.active_until and user.tier.active_until > datetime.now(datetime.now().astimezone().tzinfo):
            return ProfileTier.SUBSCRIPTION
        
        # If user was CONSUMABLE_ACTIVE but has no active subscription, they become FREE
        # This happens when their consumable package has fallback but no active subscription
        if user.tier.tier == ProfileTier.CONSUMABLE_ACTIVE:
            return ProfileTier.FREE
        
        # Default to FREE for any other cases
        return ProfileTier.FREE
