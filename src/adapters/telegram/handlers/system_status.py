from aiogram import types, Router
from aiogram.filters import Command
from aiogram.types import Message
from interfaces import UserTrafficInterface
from model.repr.data import convert_size_readable
from .base import create_router
from ..services.status_service import StatusService
from ..formatters.server_status import ServerStatusFormatter


router = create_router()


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Hello!\n"
        "Just forward me a message from herald\n"
        "Or use available commands:\n\n"
        "<b>User Management:</b>\n"
        "/user &lt;uuid|email&gt; - get user info\n"
        "/top_users - get top 15 users by traffic\n\n"
        "<b>Server Management:</b>\n"
        "/servers - list and manage servers\n"
        "/server &lt;uuid&gt; - server details\n"
        "/status - quick server health check\n\n"
        "<b>Region Management:</b>\n"
        "/regions - list and manage regions\n"
        "/region &lt;uuid&gt; - region details\n\n"
        "<b>Reports:</b>\n"
        "/data_report - traffic report by time period\n",
        parse_mode="HTML"
    )


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    try:
        statuses, cached_usage = await StatusService.get_server_status_data()
        messages = ServerStatusFormatter.format_server_statuses(statuses, cached_usage)
        for msg in messages:
            await message.answer(msg, parse_mode="HTML")
    except Exception as e:
        await message.answer(
            "Unable to retrieve status.. =(\n"
            f"{e}"
        )


@router.message(Command("top_users"))
async def cmd_user_usage(message: Message) -> None:
    try:
        exceeding_users = await UserTrafficInterface.get_top_users_by_traffic(limit=15)
        lines: list[str] = []
        for user in exceeding_users:
            uid, total = user
            readable_total = convert_size_readable(total)
            limit = await UserTrafficInterface(uid).current_limit()
            readable_limit = convert_size_readable(limit) if limit else "Unlimited"
            lines.append(
                f"<code>{uid}</code>\n"
                f" └ usage: <b>{readable_total}</b>\n"
                f" └ limit: <b>{readable_limit}</b>\n"
            )
        if not lines:
            await message.answer("No users found in traffic usage set.")
        msg = "\n".join(lines)
        if len(msg) > 4096:
            msg = msg[:4090] + "…"
        await message.answer(msg, parse_mode="HTML")
    except Exception:
        await message.answer(
            "Unable to top usage status.. =("
        )


@router.message(Command('thread_id'))
async def get_thread_id(message: types.Message):
    thread_id = message.message_thread_id
    if thread_id:
        await message.reply(f"Thread id: {thread_id}")
    else:
        await message.reply("This message is not in thread")