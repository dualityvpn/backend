"""Inline keyboards for server admin navigation."""
from typing import Optional
from uuid import UUID
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from model.vpn.server import VPNServer
from model.vpn.status import ServerStatus
from .traffic_report import PERIOD_MAP


SERVERS_PER_PAGE = 5


def servers_list_keyboard(
    servers: list[VPNServer],
    page: int,
    total_pages: int,
    health_map: Optional[dict[UUID, ServerStatus]] = None,
    get_button_text: callable = None
) -> InlineKeyboardMarkup:
    """Build inline keyboard for servers list with clickable server buttons."""
    from ..formatters.server_admin import ServerAdminFormatter

    health_map = health_map or {}
    buttons = []

    # Calculate page slice
    start = page * SERVERS_PER_PAGE
    end = min(start + SERVERS_PER_PAGE, len(servers))

    # Server buttons - one per row
    for srv in servers[start:end]:
        health = health_map.get(srv.uuid)
        if get_button_text:
            text = get_button_text(srv, health)
        else:
            text = ServerAdminFormatter.get_server_button_text(srv, health)
        buttons.append([
            InlineKeyboardButton(text=text, callback_data=f"srv:view:{srv.uuid}")
        ])

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"srv:list:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="srv:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"srv:list:{page + 1}"))
        buttons.append(nav_row)

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_detail_keyboard(server_id: UUID, is_enabled: bool) -> InlineKeyboardMarkup:
    """Build inline keyboard for server details view."""
    sid = str(server_id)

    # Enable/Disable button
    if is_enabled:
        toggle_btn = InlineKeyboardButton(text="❌ Disable", callback_data=f"srv:disable:{sid}")
    else:
        toggle_btn = InlineKeyboardButton(text="✅ Enable", callback_data=f"srv:enable:{sid}")

    buttons = [
        [toggle_btn],
        [
            InlineKeyboardButton(text="📡 Health", callback_data=f"srv:health:{sid}"),
            InlineKeyboardButton(text="📊 Reports", callback_data=f"srv:rpt:{sid}"),
        ],
        [InlineKeyboardButton(text="👥 Top Users", callback_data=f"srv:users:{sid}:0")],
        [InlineKeyboardButton(text="<< Back to Servers", callback_data="srv:list:0")],
    ]

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_health_keyboard(server_id: UUID) -> InlineKeyboardMarkup:
    """Build inline keyboard for server health view."""
    sid = str(server_id)
    buttons = [
        [InlineKeyboardButton(text="🔄 Refresh", callback_data=f"srv:health:{sid}")],
        [InlineKeyboardButton(text="<< Back to Server", callback_data=f"srv:view:{sid}")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_reports_keyboard(server_id: UUID) -> InlineKeyboardMarkup:
    """Build inline keyboard for server reports period selection."""
    sid = str(server_id)
    buttons = [
        [
            InlineKeyboardButton(text="1h", callback_data=f"srv:rpt:{sid}:1h"),
            InlineKeyboardButton(text="3h", callback_data=f"srv:rpt:{sid}:3h"),
            InlineKeyboardButton(text="12h", callback_data=f"srv:rpt:{sid}:12h"),
        ],
        [
            InlineKeyboardButton(text="24h", callback_data=f"srv:rpt:{sid}:24h"),
            InlineKeyboardButton(text="3d", callback_data=f"srv:rpt:{sid}:3d"),
            InlineKeyboardButton(text="7d", callback_data=f"srv:rpt:{sid}:7d"),
        ],
        [InlineKeyboardButton(text="<< Back to Server", callback_data=f"srv:view:{sid}")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_traffic_keyboard(server_id: UUID, period: str = "24h") -> InlineKeyboardMarkup:
    """Build inline keyboard for server traffic view with period selection."""
    sid = str(server_id)
    buttons = [
        # Period selection row
        [
            InlineKeyboardButton(
                text=f"{'[1h]' if period == '1h' else '1h'}",
                callback_data=f"srv:rpt:{sid}:1h"
            ),
            InlineKeyboardButton(
                text=f"{'[3h]' if period == '3h' else '3h'}",
                callback_data=f"srv:rpt:{sid}:3h"
            ),
            InlineKeyboardButton(
                text=f"{'[12h]' if period == '12h' else '12h'}",
                callback_data=f"srv:rpt:{sid}:12h"
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"{'[24h]' if period == '24h' else '24h'}",
                callback_data=f"srv:rpt:{sid}:24h"
            ),
            InlineKeyboardButton(
                text=f"{'[3d]' if period == '3d' else '3d'}",
                callback_data=f"srv:rpt:{sid}:3d"
            ),
            InlineKeyboardButton(
                text=f"{'[7d]' if period == '7d' else '7d'}",
                callback_data=f"srv:rpt:{sid}:7d"
            ),
        ],
        [InlineKeyboardButton(text="👥 Top Users", callback_data=f"srv:users:{sid}:0")],
        [InlineKeyboardButton(text="<< Back to Server", callback_data=f"srv:view:{sid}")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_top_users_keyboard(server_id: UUID, page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Build inline keyboard for server top users view with pagination."""
    sid = str(server_id)
    buttons = []

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"srv:users:{sid}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="srv:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"srv:users:{sid}:{page + 1}"))
        buttons.append(nav_row)

    # Back button
    buttons.append([InlineKeyboardButton(text="<< Back to Server", callback_data=f"srv:view:{sid}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def server_action_result_keyboard(server_id: UUID) -> InlineKeyboardMarkup:
    """Build inline keyboard after server action (enable/disable)."""
    sid = str(server_id)
    buttons = [
        [InlineKeyboardButton(text="🔄 Refresh Server", callback_data=f"srv:view:{sid}")],
        [InlineKeyboardButton(text="<< Back to Servers", callback_data="srv:list:0")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
