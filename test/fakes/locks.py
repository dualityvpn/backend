"""A stand-in for the distributed lock (DMELock)."""
from unittest.mock import MagicMock


class FakeLock:
    """Async-context-manager stand-in for DMELock."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def owned(self) -> bool:
        return True

    async def acquire(self, *args, **kwargs) -> bool:
        return True

    async def release(self) -> None:
        return None

    @classmethod
    def factory(cls) -> MagicMock:
        """What a patched DMELock is replaced with: create_lock gives a lock that is always free."""
        factory = MagicMock()
        factory.create_lock = MagicMock(return_value=cls())
        return factory
