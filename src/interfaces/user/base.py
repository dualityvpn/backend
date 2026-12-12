from uuid import UUID
from model.account import UserAccount
from model.cache.user import CachedUser
from model.cache.limits import UserLimit
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import cache_storage
from adapters.telegram import get_herald


class UserInterfaceABC:

    def __init__(self, user_id: UUID):
        self.user_id = user_id
        self._cached_user: CachedUser | None = None
        self._user_account: UserAccount | None = None

    async def lazy_cached_user(self) -> CachedUser:
        if not self._cached_user:
            self._cached_user = await CachedUser.get(self.user_id)
        return self._cached_user

    async def lazy_user_account(self) -> UserAccount:
        if not self._user_account:
            q = AndQueryUnit()
            q.add(QueryBuilder({"uuid": str(self.user_id)}))
            _account: UserAccount | None = await get_user_storage().get_single(spec=q)
            if not _account:
                raise RuntimeError(f"Unable to find user account: {self.user_id}")
            self._user_account = _account
        return self._user_account


class UserInterface(UserInterfaceABC):
    def __init__(self, user_id: UUID):
        super().__init__(user_id)
        self.cache = cache_storage()
        self.herald = get_herald()
        self.monitoring_enabled: bool = True

    async def send_telegram(self, message: str):
        if self.monitoring_enabled:
            await self.herald.send_server_event(message)

    async def is_suspended(self) -> bool:
        return bool(await self.cache.get(f"usage:suspended:{str(self.user_id)}"))

    async def _unsuspend(self):
        """
        NB: This method should only be called using limit and usage mutating methods
        Unsuspends the user by removing the suspension flag from the cache.
        Allows the user to reconnect and use the service again.
        New access will be granted after first connect to server.
        """
        await self.cache.delete(
            f"usage:suspended:{str(self.user_id)}",
            f"usage:warned:{str(self.user_id)}"
        )

    async def _suspend(self, exat: int | None = None):
        await self.cache.set(f"usage:suspended:{str(self.user_id)}", 1, exat=exat)
