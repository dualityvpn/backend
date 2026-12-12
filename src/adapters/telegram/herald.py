from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from settings import Settings
import platform


class DualityHerald(Bot):
    _instance = None
    _initialized = False

    def __new__(cls, token: str, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, token: str, **kwargs):
        # Prevent re-initialization which would create new aiohttp sessions
        if DualityHerald._initialized:
            return
        super().__init__(token=token, **kwargs)
        DualityHerald._initialized = True

    async def close(self) -> None:
        """Close the bot's aiohttp session to prevent resource leaks."""
        if self.session and not self.session.closed:
            await self.session.close()
        DualityHerald._initialized = False

    async def send_server_event(
            self,
            text: str,
            chat_id: int | str = Settings.TELEGRAM_CHANNEL_ID,
            message_thread_id: int = Settings.TELEGRAM_HERALD_THREAD,
            env: str = Settings.ENVIRONMENT,
            parse_mode: str = None
    ) -> None:
        if not Settings.TELEGRAM_HERALD_ENABLED:
            return
        text: str = f"[{env.capitalize()}-{platform.node()}]:\n{text}"
        try:
            await self.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=parse_mode,
                message_thread_id=message_thread_id
            )
        except TelegramAPIError:
            pass
        except Exception:   # noqa
            pass


class SilentHerald:
    """Stands in for the herald when it is switched off: a deployment without the operators' bot
    has no token to build a Bot from, and every event is dropped anyway."""

    async def send_server_event(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        return None

    async def close(self) -> None:
        return None


def get_herald() -> DualityHerald | SilentHerald:
    if not Settings.TELEGRAM_HERALD_ENABLED:
        return SilentHerald()
    return DualityHerald(token=Settings.TELEGRAM_HERALD_TOKEN)
