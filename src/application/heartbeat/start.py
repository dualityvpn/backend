import asyncio
import logging
from application.setup.catalog import require_catalog
from application.setup.logging import __setup_logging__
from application.setup.loop import __setup_loop_policy__
from application.heartbeat.bootstrap import TrafficHeartBeat
from settings import Settings
from usecases.storage.shortcuts import redis_stream
from adapters.telegram.officer import DualityTelegramOfficer, dispatcher
from sdk.utils import shutdown_background_tasks
from adapters.vpn_server.xrayduality import close_shared_client

logger = logging.getLogger(__name__)


async def cleanup():
    """Cleanup resources on shutdown."""
    await shutdown_background_tasks()

    await close_shared_client()

    # Close Telegram officer's aiohttp session
    if DualityTelegramOfficer._instance:
        try:
            await DualityTelegramOfficer._instance.close()
        except Exception as e:
            logger.warning(f"Error closing telegram officer session: {e}")


async def main():
    __setup_loop_policy__()
    __setup_logging__()
    require_catalog()
    redis = redis_stream()

    heartbeat = TrafficHeartBeat(
        control_enabled=Settings.TRAFFIC_CONTROL_ENABLED,
        interval=Settings.TRAFFIC_MONITOR_HEARTBEAT,
        traffic_log_enabled=Settings.TRAFFIC_LOG_ENABLED,
    )
    await heartbeat.ensure_group_exists(redis)

    tasks = [
        heartbeat.consume_stream(),
        heartbeat.beat(),
        heartbeat.log_worker(batch_size=500, flush_interval=2)
    ]

    tg_officer = None
    if Settings.TELEGRAM_OFFICER_ENABLED and Settings.TELEGRAM_HERALD_TOKEN:
        tg_officer = DualityTelegramOfficer(token=Settings.TELEGRAM_HERALD_TOKEN)
        tasks.append(dispatcher.start_polling(tg_officer))

    try:
        await asyncio.gather(*tasks)
    finally:
        await cleanup()

if __name__ == "__main__":
    asyncio.run(main())
