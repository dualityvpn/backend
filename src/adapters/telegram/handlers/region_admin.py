"""Handler for region management commands and callbacks."""
import logging
from uuid import UUID
from aiogram import F
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery
from aiogram.exceptions import TelegramBadRequest

from .base import create_router

logger = logging.getLogger(__name__)
from ..services.admin_service import AdminService
from ..services.status_service import StatusService
from ..formatters.region_admin import RegionAdminFormatter
from ..keyboards.region_admin import (
    regions_list_keyboard,
    region_detail_keyboard,
    region_servers_keyboard,
    add_server_keyboard,
    region_traffic_keyboard,
    region_top_users_keyboard,
    region_reports_keyboard,
)
from ..keyboards.traffic_report import PERIOD_MAP


router = create_router()

# In-memory cache for pagination
# Key: chat_id, Value: list of regions
_regions_cache: dict[int, list] = {}
_region_servers_cache: dict[tuple[int, UUID], list] = {}
_available_servers_cache: dict[tuple[int, UUID], list] = {}


@router.message(Command("regions"))
async def cmd_regions(message: Message) -> None:
    """Handle /regions command - show region list."""
    try:
        regions = await AdminService.list_regions()
        _regions_cache[message.chat.id] = regions

        total = len(regions)
        total_pages = max(1, (total + 4) // 5)  # 5 regions per page
        start, end = 0, min(5, total)

        text = RegionAdminFormatter.format_region_list_header(total, start, end)
        await message.answer(
            text,
            parse_mode="HTML",
            reply_markup=regions_list_keyboard(regions, 0, total_pages)
        )
    except Exception as e:
        await message.answer(f"Unable to fetch regions: {str(e)[:100]}")


@router.message(Command("region"))
async def cmd_region(message: Message, command: CommandObject) -> None:
    """Handle /region <uuid> command - show region details."""
    if not command.args:
        await message.answer("Usage: /region <uuid>")
        return

    try:
        region_id = UUID(command.args.strip())
    except ValueError:
        await message.answer("Invalid UUID format")
        return

    region = await AdminService.get_region(region_id)
    if not region:
        await message.answer("Region not found")
        return

    # Get traffic data
    total_uplink, total_downlink = await AdminService.get_region_traffic(region_id)

    text = RegionAdminFormatter.format_region_details(
        region, len(region.servers), total_uplink, total_downlink
    )
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=region_detail_keyboard(region_id, region.is_available)
    )


@router.callback_query(F.data == "rgn:noop")
async def on_region_noop(cb: CallbackQuery) -> None:
    """Handle noop callback (pagination indicator)."""
    await cb.answer()


@router.callback_query(F.data.startswith("rgn:list:"))
async def on_region_list(cb: CallbackQuery) -> None:
    """Handle region list pagination."""
    try:
        page = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        page = 0

    # Use cached regions or fetch fresh
    regions = _regions_cache.get(cb.message.chat.id)
    if not regions:
        regions = await AdminService.list_regions()
        _regions_cache[cb.message.chat.id] = regions

    total = len(regions)
    total_pages = max(1, (total + 4) // 5)  # 5 regions per page
    start = page * 5
    end = min(start + 5, total)

    text = RegionAdminFormatter.format_region_list_header(total, start, end)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=regions_list_keyboard(regions, page, total_pages)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("rgn:view:"))
async def on_region_view(cb: CallbackQuery) -> None:
    """Handle region details view."""
    try:
        region_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid region ID", show_alert=True)
        return

    region = await AdminService.get_region(region_id)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    # Get traffic data
    total_uplink, total_downlink = await AdminService.get_region_traffic(region_id)

    text = RegionAdminFormatter.format_region_details(
        region, len(region.servers), total_uplink, total_downlink
    )

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=region_detail_keyboard(region_id, region.is_available)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("rgn:enable:"))
async def on_region_enable(cb: CallbackQuery) -> None:
    """Handle region enable action."""
    try:
        region_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid region ID", show_alert=True)
        return

    success, message = await AdminService.enable_region(region_id)

    if success:
        # Invalidate cache
        _regions_cache.pop(cb.message.chat.id, None)

        # Refresh region view
        region = await AdminService.get_region(region_id)
        if region:
            total_uplink, total_downlink = await AdminService.get_region_traffic(region_id)
            result_text = RegionAdminFormatter.format_action_result(success, message)
            text = f"{result_text}\n\n{RegionAdminFormatter.format_region_details(region, len(region.servers), total_uplink, total_downlink)}"
            try:
                await cb.message.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=region_detail_keyboard(region_id, region.is_available)
                )
            except TelegramBadRequest:
                pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("rgn:disable:"))
async def on_region_disable(cb: CallbackQuery) -> None:
    """Handle region disable action."""
    try:
        region_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid region ID", show_alert=True)
        return

    success, message = await AdminService.disable_region(region_id)

    if success:
        # Invalidate cache
        _regions_cache.pop(cb.message.chat.id, None)

        # Refresh region view
        region = await AdminService.get_region(region_id)
        if region:
            total_uplink, total_downlink = await AdminService.get_region_traffic(region_id)
            result_text = RegionAdminFormatter.format_action_result(success, message)
            text = f"{result_text}\n\n{RegionAdminFormatter.format_region_details(region, len(region.servers), total_uplink, total_downlink)}"
            try:
                await cb.message.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=region_detail_keyboard(region_id, region.is_available)
                )
            except TelegramBadRequest:
                pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("rgn:servers:"))
async def on_region_servers(cb: CallbackQuery) -> None:
    """Handle region servers view with pagination."""
    logger.info(f"on_region_servers called with data: {cb.data}")
    try:
        parts = cb.data.split(":")
        try:
            region_id = UUID(parts[2])
            page = int(parts[3]) if len(parts) > 3 else 0
        except (IndexError, ValueError) as e:
            logger.error(f"Failed to parse callback data: {cb.data}, error: {e}")
            await cb.answer(f"Invalid request: {e}", show_alert=True)
            return

        # Get servers in region
        cache_key = (cb.message.chat.id, region_id)
        servers = _region_servers_cache.get(cache_key)
        if servers is None:
            servers = await AdminService.get_servers_in_region(region_id)
            _region_servers_cache[cache_key] = servers

        logger.info(f"Found {len(servers)} servers in region {region_id}")

        # Get health statuses
        statuses, _ = await StatusService.get_server_status_data()
        health_map = {s.server_id: s for s in statuses}

        text, total_pages = RegionAdminFormatter.format_region_servers_page(
            servers, region_id, page, health_map
        )

        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=region_servers_keyboard(region_id, servers, page, total_pages)
            )
        except TelegramBadRequest as e:
            logger.warning(f"TelegramBadRequest in on_region_servers: {e}")
        await cb.answer()
    except Exception as e:
        logger.exception(f"Unexpected error in on_region_servers: {e}")
        await cb.answer(f"Error: {str(e)[:50]}", show_alert=True)


# IMPORTANT: rgn:add-srv: must be registered BEFORE rgn:add: to avoid pattern conflict
@router.callback_query(F.data.startswith("rgn:add-srv:"))
async def on_region_add_server_confirm(cb: CallbackQuery) -> None:
    """Handle add server to region - confirm action (uses short UUIDs)."""
    parts = cb.data.split(":")
    try:
        rid_short = parts[2]  # 12-char short UUID
        sid_short = parts[3]  # 12-char short UUID
    except IndexError:
        await cb.answer("Invalid request", show_alert=True)
        return

    # Resolve short UUIDs to full UUIDs
    region = await AdminService.find_region_by_short_id(rid_short)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    server = await AdminService.find_server_by_short_id(sid_short)
    if not server:
        await cb.answer("Server not found", show_alert=True)
        return

    region_id = region.id
    server_id = server.uuid

    success, message = await AdminService.add_server_to_region(region_id, server_id)

    if success:
        # Invalidate caches
        cache_key = (cb.message.chat.id, region_id)
        _region_servers_cache.pop(cache_key, None)
        _available_servers_cache.pop(cache_key, None)
        _regions_cache.pop(cb.message.chat.id, None)

        # Show updated servers list
        servers = await AdminService.get_servers_in_region(region_id)
        _region_servers_cache[cache_key] = servers

        statuses, _ = await StatusService.get_server_status_data()
        health_map = {s.server_id: s for s in statuses}

        result_text = RegionAdminFormatter.format_action_result(success, message)
        text, total_pages = RegionAdminFormatter.format_region_servers_page(
            servers, region_id, 0, health_map
        )
        text = f"{result_text}\n\n{text}"

        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=region_servers_keyboard(region_id, servers, 0, total_pages)
            )
        except TelegramBadRequest:
            pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("rgn:add:"))
async def on_region_add_server_select(cb: CallbackQuery) -> None:
    """Handle add server to region - show available servers."""
    parts = cb.data.split(":")
    try:
        region_id = UUID(parts[2])
        page = int(parts[3]) if len(parts) > 3 else 0
    except (IndexError, ValueError) as e:
        await cb.answer(f"Invalid request: {e}", show_alert=True)
        return

    # Get available servers not in region
    cache_key = (cb.message.chat.id, region_id)
    servers = _available_servers_cache.get(cache_key)
    if servers is None:
        servers = await AdminService.get_available_servers_for_region(region_id)
        _available_servers_cache[cache_key] = servers

    text, total_pages = RegionAdminFormatter.format_available_servers_page(
        servers, region_id, page
    )

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=add_server_keyboard(region_id, servers, page, total_pages)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("rgn:rm:"))
async def on_region_remove_server(cb: CallbackQuery) -> None:
    """Handle remove server from region (uses short UUIDs)."""
    parts = cb.data.split(":")
    try:
        rid_short = parts[2]  # 12-char short UUID
        sid_short = parts[3]  # 12-char short UUID
    except IndexError:
        await cb.answer("Invalid request", show_alert=True)
        return

    # Resolve short UUIDs to full UUIDs
    region = await AdminService.find_region_by_short_id(rid_short)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    server = await AdminService.find_server_in_region_by_short_id(region.id, sid_short)
    if not server:
        await cb.answer("Server not found in region", show_alert=True)
        return

    region_id = region.id
    server_id = server.uuid

    success, message = await AdminService.remove_server_from_region(region_id, server_id)

    if success:
        # Invalidate caches
        cache_key = (cb.message.chat.id, region_id)
        _region_servers_cache.pop(cache_key, None)
        _available_servers_cache.pop(cache_key, None)
        _regions_cache.pop(cb.message.chat.id, None)

        # Show updated servers list
        servers = await AdminService.get_servers_in_region(region_id)
        _region_servers_cache[cache_key] = servers

        statuses, _ = await StatusService.get_server_status_data()
        health_map = {s.server_id: s for s in statuses}

        result_text = RegionAdminFormatter.format_action_result(success, message)
        text, total_pages = RegionAdminFormatter.format_region_servers_page(
            servers, region_id, 0, health_map
        )
        text = f"{result_text}\n\n{text}"

        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=region_servers_keyboard(region_id, servers, 0, total_pages)
            )
        except TelegramBadRequest:
            pass
    else:
        await cb.answer(message, show_alert=True)
        return

    await cb.answer(message, show_alert=True)


@router.callback_query(F.data.startswith("rgn:rpt:"))
async def on_region_reports(cb: CallbackQuery) -> None:
    """Handle region reports view - period selection or specific period."""
    parts = cb.data.split(":")
    try:
        region_id = UUID(parts[2])
        period = parts[3] if len(parts) > 3 else None
    except (IndexError, ValueError):
        await cb.answer("Invalid region ID", show_alert=True)
        return

    region = await AdminService.get_region(region_id)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    if period is None:
        # Show period selection menu
        text = RegionAdminFormatter.format_reports_menu(region)
        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=region_reports_keyboard(region_id)
            )
        except TelegramBadRequest:
            pass
    else:
        # Show traffic for specific period
        period_hours = PERIOD_MAP.get(period, 24)
        total_uplink, total_downlink = await AdminService.get_region_traffic(
            region_id, period_hours=period_hours
        )
        text = RegionAdminFormatter.format_region_traffic(
            region, total_uplink, total_downlink, period_label=period
        )

        try:
            await cb.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=region_traffic_keyboard(region_id, period)
            )
        except TelegramBadRequest:
            pass

    await cb.answer()


@router.callback_query(F.data.startswith("rgn:traffic:"))
async def on_region_traffic(cb: CallbackQuery) -> None:
    """Handle region traffic view (legacy - redirects to reports menu)."""
    try:
        region_id = UUID(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer("Invalid region ID", show_alert=True)
        return

    region = await AdminService.get_region(region_id)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    # Redirect to reports menu
    text = RegionAdminFormatter.format_reports_menu(region)

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=region_reports_keyboard(region_id)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("rgn:users:"))
async def on_region_users(cb: CallbackQuery) -> None:
    """Handle region top users view with pagination."""
    parts = cb.data.split(":")
    try:
        region_id = UUID(parts[2])
        page = int(parts[3]) if len(parts) > 3 else 0
    except (IndexError, ValueError):
        await cb.answer("Invalid request", show_alert=True)
        return

    region = await AdminService.get_region(region_id)
    if not region:
        await cb.answer("Region not found", show_alert=True)
        return

    users = await AdminService.get_top_users_for_region(region_id)
    text, total_pages = RegionAdminFormatter.format_region_top_users_page(
        users, region, page
    )

    try:
        await cb.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=region_top_users_keyboard(region_id, page, total_pages)
        )
    except TelegramBadRequest:
        pass
    await cb.answer()


# Debug: catch-all for any rgn: callbacks that didn't match above
@router.callback_query(F.data.startswith("rgn:"))
async def on_region_debug_catchall(cb: CallbackQuery) -> None:
    """Debug handler to catch unmatched rgn: callbacks."""
    logger.warning(f"UNMATCHED rgn callback: {cb.data}")
    await cb.answer(f"Unmatched: {cb.data[:30]}", show_alert=True)