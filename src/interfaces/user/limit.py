from model.cache.limits import UserLimit
from model.traffic.package import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from model.traffic.package_code import UnknownPackageCode, package_code, package_of_code
from model.repr.data import convert_size_readable
from .base import UserInterface


class UserLimitInterface(UserInterface):
    """
    This interface is used to interact with user limits
    It provides methods to set, remove, and check user traffic limits.
    """

    async def set_limit(self, package: DataPackage):
        """
        Set a new limit for the user.
        This will overwrite the existing limit value in Redis.
        """
        await UserLimit.set_package_id(user_id=self.user_id, package_id=package_code(package.id))
        await UserLimit.set_new_limit(user_id=self.user_id, new_limit=package.size)
        await self.send_telegram(f"limits: new limit set {convert_size_readable(package.size)}\n{self.user_id}")

    async def remove_limit(self):
        """
        Remove user traffic limit.
        This will also unsuspend the user if they are currently suspended.
        Effectively, this will allow the user to use the service without any traffic restrictions.
        """
        await self._unsuspend()
        await UserLimit.remove(self.user_id)

    async def exceeded(self, amount: int) -> bool:
        """
        Check if the user has exceeded their limit by the given amount.
        Returns True if the user has exceeded their limit, False otherwise.
        """
        user_limit: UserLimit | None = await UserLimit.get(self.user_id)
        if not user_limit:
            return False
        exceeded: bool = amount > user_limit.limit
        return exceeded

    async def extend_limit(self, package: DataPackage, unsuspend: bool = True) -> int:
        """
        Extend the user's traffic limit by the given package size.
        """
        user_limit: UserLimit | None = await UserLimit.get(self.user_id)
        if not user_limit:
            await self.set_limit(package=package)
            return package.size
        await UserLimit.set_package_id(user_id=self.user_id, package_id=package_code(package.id))
        total: int = await user_limit.extend_limit(package_size=package.size)
        if unsuspend:
            await self._unsuspend()
        await self.send_telegram(
            f"limits: limits extended by {convert_size_readable(package.size)}\n"
            f"{self.user_id}::{convert_size_readable(total)}"
        )

    async def current_limit(self) -> int | None:
        """
        Get the current traffic limit for the user.
        Returns None if no limit is set.
        """
        user_limit: UserLimit | None = await UserLimit.get(self.user_id)
        if not user_limit:
            return None
        return user_limit.limit

    async def current_package(self) -> DataPackage:
        package_id: str | None = await UserLimit.get_package_id(self.user_id)
        if package_id:
            try:
                return package_factory(package_of_code(package_id))
            except UnknownPackageCode:
                return package_factory(PackageID.DEFAULT)
        return package_factory(PackageID.DEFAULT)
