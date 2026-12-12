from typing import Awaitable
import asyncio
import logging

logger = logging.getLogger("sdk.utils")

_background_tasks = set()


def mask_uuid(uuid_val) -> str:
    """Mask UUID for logging - show only first 8 chars to prevent PII exposure."""
    uuid_str = str(uuid_val)
    if len(uuid_str) >= 8:
        return f"{uuid_str[:8]}..."
    return "****"


def fire_and_forget(coro: Awaitable, name: str = "", timeout: None | int = None):
    if not hasattr(coro, '__await__'):
        raise TypeError("Expected an awaitable coroutine")

    async def runner():
        try:
            if timeout is not None:
                await asyncio.wait_for(coro, timeout=timeout)
            else:
                await coro
        except asyncio.TimeoutError:
            logger.info("[%s] Fire-and-forget task timed out after %s seconds", name, timeout)
        except Exception as e:
            logger.exception("[%s] Fire-and-forget task raised exception: %s", name, e)

    task = asyncio.create_task(runner(), name=name)
    _background_tasks.add(task)
    task.add_done_callback(_log_unhandled_exceptions)
    task.add_done_callback(_background_tasks.discard)
    return task


async def shutdown_background_tasks():
    """Cancel all background tasks and wait for them to finish"""
    if _background_tasks:
        for task in _background_tasks.copy():
            task.cancel()
        await asyncio.gather(*_background_tasks, return_exceptions=True)
        _background_tasks.clear()


def _log_unhandled_exceptions(task: asyncio.Task):
    try:
        task.result()
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    except Exception as e:
        logger.warning("[%s] Fire-and-forget task error: %s", task.get_name(), e)
