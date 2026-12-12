from sys import platform
import asyncio
from settings import Settings


def __setup_loop_policy__():
    if Settings.DEBUG:
        asyncio.get_event_loop().set_debug(True)
    if platform == 'win32':
        return
    import uvloop
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
