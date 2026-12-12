import re
from uuid import UUID
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message
from aiogram.filters import BaseFilter
from settings import Settings


class UsernameWhitelist(BaseFilter):

    @staticmethod
    def normalize(username: str | None) -> str:
        if not username:
            return ""
        return username.strip().lstrip("@").lower()

    def __init__(self, allowed: set[str]):
        self.allowed = {self.normalize(u) for u in allowed}

    async def __call__(self, message: Message) -> bool:
        username = (message.from_user.username or "").lower()
        if username in self.allowed:
            return True
        # await message.answer("Nothing to see here")
        return False


class DualityTelegramOfficer(Bot):
    _instance = None
    _initialized = False

    def __new__(cls, token: str, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, token: str, **kwargs):
        # Prevent re-initialization which would create new aiohttp sessions
        if DualityTelegramOfficer._initialized:
            return
        super().__init__(token=token, **kwargs)
        DualityTelegramOfficer._initialized = True

    async def close(self) -> None:
        """Close the bot's aiohttp session to prevent resource leaks."""
        if self.session and not self.session.closed:
            await self.session.close()
        DualityTelegramOfficer._initialized = False

    UUID_RE = re.compile(
        r"\b"  #
        r"[0-9a-f]{8}"  # 8 hex
        r"-[0-9a-f]{4}"  # - 4 hex
        r"-[1-5][0-9a-f]{3}"  # -  1–5 + 3 hex
        r"-[89ab][0-9a-f]{3}"  # - 10xx + 3 hex
        r"-[0-9a-f]{12}"  # - 12 hex
        r"\b",
        re.IGNORECASE,
    )


def create_router() -> Router:
    """Create a router with username whitelist filter applied."""
    router = Router()
    router.message.filter(UsernameWhitelist(Settings.TELEGRAM_SUPER_USERS))
    return router


def create_dispatcher() -> Dispatcher:
    """Create and configure the main dispatcher."""
    return Dispatcher()