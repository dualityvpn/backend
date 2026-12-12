"""Handler for server management commands and callbacks."""
from uuid import UUID
from aiogram import F
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery
from aiogram.exceptions import TelegramBadRequest

from .base import create_router
from ..services.admin_service import AdminService
from ..services.status_service import StatusService
from ..formatters.server_admin import ServerAdminFormatter
from ..keyboards.server_admin import (
    servers_list_keyboard,
    server_detail_keyboard,
    server_health_keyboard,
    server_traffic_keyboard,
    server_top_users_keyboard,
    server_action_result_keyboard,
    server_reports_keyboard,
)
from ..keyboards.traffic_report import PERIOD_MAP


router = create_router()

# In-memory cache for pagination
# Key: chat_id, Value: list of servers
_servers_cache: dict[int, list] = {}


@router.message(Command("servers"))
async def cmd_servers(message: Message) -> None:
    """Handle /servers command - show server list."""
    try:
        servers = await AdminService.list_servers()
        _servers_cache[message.chat.id] = servers

        # Get health statuses for all servers
        statuses, _ = await StatusService.get_server_status_data()
        health_map = {s.server_id: s for s in statuses}

        total = len(servers)
        total_pages = max(1, (total + 4) // 5)  # 5 servers per page
        start, end = 0, min(5, total)

        text = ServerAdminFormatter.format_server_list_header(total, start, end)
        await message.answer(
            text,
            parse_mode="HTML",
            reply_markup=servers_list_keyboard(servers, 0, total_pages, health_map)
        )
    except Exception as e:
        await message.answer(f"Unable to fetch servers: {str(e)[:100]}")


@router.message(Command("server"))
async def cmd_server(message: Message, command: CommandObject) -> None:
    """Handle /server <uuid> command - show server details."""
    if not command.args:
        await message.answer("Usage: /server <uuid>")
        return

    try:
        server_id = UUID(command.args.strip())
    except ValueError:
        await message.answer("Invalid UUID format")
        return

    server, health, usage = await AdminService.get_server_with_health(server_id)
    if not server:
        await message.answer("Server not found or not deployed")
        return

    # Get traffic data
    traffic = await AdminService.get_server_traffic(server_id)

    text = ServerAdminFormatter.format_server_details(server, health, usage, traffic)
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=server_detail_keyboard(server_id, server.is_available)
    )


@router.callback_query(F.data == "srv:noop")
async def on_server_noop(cb: CallbackQuery) -> None:
    """Handle noop callback (pagination indicator)."""
    await cb.answer()


@router.callback_query(F.data.startswith("srv:list:"))
async def on_server_list(cb: CallbackQuery) -> None:
    """Handle server list pagination."""
    try:
        page = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        page = 0

    # Use cached servers or fetch fresh
    servers = _servers_cache.get(cb.message.chat.id)
    if not servers:
        servers = await AdminService.list_servers()
        _servers_cache[cb.message.chat.id] = servers

    # Get health statuses
    statuses, _ = await StatusService.get_server_status_data()
    health_map = {s.server_id: s for s in statuses}

    total = len(servers)
    total_pages = max(1, (total + 4) // 5)  # 5 servers per page
    start = page * 5
    end = min(start + 5, total)

    text = ServerAdminFormatter.format_server_list_header(total, start, end)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=servers_list_keyboard(servers, page, total_pages, health_map)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("srv:view:"))
async def on_server_view(cb: CallbackQuery) -> None:
    """Handle server details view."""
    try:
        server_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    server, health, usage = await AdminService.get_server_with_health(server_id)
    if not server:
        await cb.answer("Server not found", show_alert=True)
        return

    # Get traffic data
    traffic = await AdminService.get_server_traffic(server_id)

    text = ServerAdminFormatter.format_server_details(server, health, usage, traffic)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=server_detail_keyboard(server_id, server.is_available)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("srv:enable:"))
async def on_server_enable(cb: CallbackQuery) -> None:
    """Handle server enable action."""
    try:
        server_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    success, message = await AdminService.enable_server(server_id)

    # Show result and refresh view
    result_text = ServerAdminFormatter.format_action_result(success, message)

    if success:
        # Invalidate cache
        _servers_cache.pop(cb.message.chat.id, None)

        # Refresh server view
        server, health, usage = await AdminService.get_server_with_health(server_id)
        if server:
            traffic = await AdminService.get_server_traffic(server_id)
            text = f"{result_text}\n\n{ServerAdminFormatter.format_server_details(server, health, usage, traffic)}"
            try:
                await cb.message.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=server_detail_keyboard(server_id, server.is_available)
                )
            except TelegramBadRequest:
                pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("srv:disable:"))
async def on_server_disable(cb: CallbackQuery) -> None:
    """Handle server disable action."""
    try:
        server_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    success, message = await AdminService.disable_server(server_id)

    # Show result and refresh view
    result_text = ServerAdminFormatter.format_action_result(success, message)

    if success:
        # Invalidate cache
        _servers_cache.pop(cb.message.chat.id, None)

        # Refresh server view
        server, health, usage = await AdminService.get_server_with_health(server_id)
        if server:
            traffic = await AdminService.get_server_traffic(server_id)
            text = f"{result_text}\n\n{ServerAdminFormatter.format_server_details(server, health, usage, traffic)}"
            try:
                await cb.message.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=server_detail_keyboard(server_id, server.is_available)
                )
            except TelegramBadRequest:
                pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("srv:health:"))
async def on_server_health(cb: CallbackQuery) -> None:
    """Handle server health view."""
    try:
        server_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    server, health, usage = await AdminService.get_server_with_health(server_id)
    if not server:
        await cb.answer("Server not found", show_alert=True)
        return

    text = ServerAdminFormatter.format_server_health(server, health, usage)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=server_health_keyboard(server_id)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("srv:rpt:"))
async def on_server_reports(cb: CallbackQuery) -> None:
    """Handle server reports view - period selection or specific period."""
    parts = cb.data.split(":")
    try:
        server_id = UUID(parts[2])
        period = parts[3] if len(parts) > 3 else None
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    server = await AdminService.get_server(server_id)
    if not server:
        await cb.answer("Server not found", show_alert=True)
        return

    if period is None:
        # Show period selection menu
        text = ServerAdminFormatter.format_reports_menu(server)
        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=server_reports_keyboard(server_id)
            )
        except TelegramBadRequest:
            pass
    else:
        # Show traffic for specific period
        period_hours = PERIOD_MAP.get(period, 24)
        traffic = await AdminService.get_server_traffic(server_id, period_hours=period_hours)
        text = ServerAdminFormatter.format_server_traffic(server, traffic, period_label=period)

        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=server_traffic_keyboard(server_id, period)
            )
        except TelegramBadRequest:
            pass

    await cb.answer()


@router.callback_query(F.data.startswith("srv:traffic:"))
async def on_server_traffic(cb: CallbackQuery) -> None:
    """Handle server traffic view (legacy - redirects to reports menu)."""
    try:
        server_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid server ID", show_alert=True)
        return

    server = await AdminService.get_server(server_id)
    if not server:
        await cb.answer("Server not found", show_alert=True)
        return

    # Redirect to reports menu
    text = ServerAdminFormatter.format_reports_menu(server)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=server_reports_keyboard(server_id)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("srv:users:"))
async def on_server_users(cb: CallbackQuery) -> None:
    """Handle server top users view with pagination."""
    parts = cb.data.split(":")
    try:
        server_id = UUID(parts[2])
        page = int(parts[3]) if len(parts) > 3 else 0
    except (IndexError, ValueError):
        await cb.answer("Invalid request", show_alert=True)
        return

    users = await AdminService.get_top_users_for_server(server_id)
    text, total_pages = ServerAdminFormatter.format_server_top_users_page(
        users, server_id, page
    )

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=server_top_users_keyboard(server_id, page, total_pages)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()
