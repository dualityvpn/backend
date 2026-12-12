"""Inline keyboards for region admin navigation."""
from uuid import UUID
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from model.vpn.server import VPNServer
from model.vpn.region import VPNRegion


REGIONS_PER_PAGE = 5


def regions_list_keyboard(
    regions: list[VPNRegion],
    page: int,
    total_pages: int,
    get_button_text: callable = None
) -> InlineKeyboardMarkup:
    """Build inline keyboard for regions list with clickable region buttons."""
    from ..formatters.region_admin import RegionAdminFormatter

    buttons = []

    # Calculate page slice
    start = page * REGIONS_PER_PAGE
    end = min(start + REGIONS_PER_PAGE, len(regions))

    # Region buttons - one per row
    for region in regions[start:end]:
        if get_button_text:
            text = get_button_text(region)
        else:
            text = RegionAdminFormatter.get_region_button_text(region)
        buttons.append([
            InlineKeyboardButton(text=text, callback_data=f"rgn:view:{region.id}")
        ])

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"rgn:list:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="rgn:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"rgn:list:{page + 1}"))
        buttons.append(nav_row)

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def region_detail_keyboard(region_id: UUID, is_enabled: bool) -> InlineKeyboardMarkup:
    """Build inline keyboard for region details view."""
    rid = str(region_id)

    # Enable/Disable button
    if is_enabled:
        toggle_btn = InlineKeyboardButton(text="❌ Disable", callback_data=f"rgn:disable:{rid}")
    else:
        toggle_btn = InlineKeyboardButton(text="✅ Enable", callback_data=f"rgn:enable:{rid}")

    buttons = [
        [toggle_btn],
        [
            InlineKeyboardButton(text="🖥 Servers", callback_data=f"rgn:servers:{rid}:0"),
            InlineKeyboardButton(text="📊 Reports", callback_data=f"rgn:rpt:{rid}"),
        ],
        [InlineKeyboardButton(text="👥 Top Users", callback_data=f"rgn:users:{rid}:0")],
        [InlineKeyboardButton(text="<< Back to Regions", callback_data="rgn:list:0")],
    ]

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _short_uuid(uuid_val: UUID) -> str:
    """Get first 12 chars of UUID (no hyphens) for callback data to fit 64-byte limit."""
    return str(uuid_val).replace("-", "")[:12]


def region_servers_keyboard(
    region_id: UUID,
    servers: list[VPNServer],
    page: int,
    total_pages: int
) -> InlineKeyboardMarkup:
    """Build inline keyboard for region servers view with remove buttons."""
    rid = str(region_id)  # Full UUID for single-UUID callbacks
    rid_short = _short_uuid(region_id)  # Short for two-UUID callbacks
    buttons = []

    # Server rows with remove buttons
    # Calculate which servers are on this page
    per_page = 5
    start = page * per_page
    end = min(start + per_page, len(servers))

    for srv in servers[start:end]:
        sid_short = _short_uuid(srv.uuid)  # Short UUID for remove button
        domain = getattr(srv.server, 'domain_name', None) or str(srv.uuid)[:8]
        # Truncate domain if too long for button
        if len(domain) > 15:
            domain = domain[:12] + "..."
        # rgn:rm:{rid_short}:{sid_short} = 7 + 12 + 1 + 12 = 32 chars - OK!
        buttons.append([
            InlineKeyboardButton(text=f"🖥 {domain}", callback_data=f"srv:view:{srv.uuid}"),
            InlineKeyboardButton(text="❌ Remove", callback_data=f"rgn:rm:{rid_short}:{sid_short}"),
        ])

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"rgn:servers:{rid}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="rgn:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"rgn:servers:{rid}:{page + 1}"))
        buttons.append(nav_row)

    # Add server button
    buttons.append([InlineKeyboardButton(text="➕ Add Server", callback_data=f"rgn:add:{rid}:0")])

    # Back button
    buttons.append([InlineKeyboardButton(text="<< Back to Region", callback_data=f"rgn:view:{rid}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def add_server_keyboard(
    region_id: UUID,
    servers: list[VPNServer],
    page: int,
    total_pages: int
) -> InlineKeyboardMarkup:
    """Build inline keyboard for selecting a server to add to region."""
    rid = str(region_id)  # Full UUID for single-UUID callbacks
    rid_short = _short_uuid(region_id)  # Short for two-UUID callbacks
    buttons = []

    # Server selection buttons
    per_page = 5
    start = page * per_page
    end = min(start + per_page, len(servers))

    for srv in servers[start:end]:
        sid_short = _short_uuid(srv.uuid)  # Short UUID
        domain = getattr(srv.server, 'domain_name', None) or str(srv.uuid)[:8]
        country = srv.country_code or "—"
        # Truncate domain if too long for button
        if len(domain) > 12:
            domain = domain[:9] + "..."
        # rgn:add-srv:{rid_short}:{sid_short} = 12 + 12 + 1 + 12 = 37 chars - OK!
        buttons.append([
            InlineKeyboardButton(
                text=f"➕ {domain} ({country})",
                callback_data=f"rgn:add-srv:{rid_short}:{sid_short}"
            )
        ])

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"rgn:add:{rid}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="rgn:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"rgn:add:{rid}:{page + 1}"))
        buttons.append(nav_row)

    # Back button
    buttons.append([InlineKeyboardButton(text="<< Back to Servers", callback_data=f"rgn:servers:{rid}:0")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def region_reports_keyboard(region_id: UUID) -> InlineKeyboardMarkup:
    """Build inline keyboard for region reports period selection."""
    rid = str(region_id)
    buttons = [
        [
            InlineKeyboardButton(text="1h", callback_data=f"rgn:rpt:{rid}:1h"),
            InlineKeyboardButton(text="3h", callback_data=f"rgn:rpt:{rid}:3h"),
            InlineKeyboardButton(text="12h", callback_data=f"rgn:rpt:{rid}:12h"),
        ],
        [
            InlineKeyboardButton(text="24h", callback_data=f"rgn:rpt:{rid}:24h"),
            InlineKeyboardButton(text="3d", callback_data=f"rgn:rpt:{rid}:3d"),
            InlineKeyboardButton(text="7d", callback_data=f"rgn:rpt:{rid}:7d"),
        ],
        [InlineKeyboardButton(text="<< Back to Region", callback_data=f"rgn:view:{rid}")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def region_traffic_keyboard(region_id: UUID, period: str = "24h") -> InlineKeyboardMarkup:
    """Build inline keyboard for region traffic view with period selection."""
    rid = str(region_id)
    buttons = [
        # Period selection row
        [
            InlineKeyboardButton(
                text=f"{'[1h]' if period == '1h' else '1h'}",
                callback_data=f"rgn:rpt:{rid}:1h"
            ),
            InlineKeyboardButton(
                text=f"{'[3h]' if period == '3h' else '3h'}",
                callback_data=f"rgn:rpt:{rid}:3h"
            ),
            InlineKeyboardButton(
                text=f"{'[12h]' if period == '12h' else '12h'}",
                callback_data=f"rgn:rpt:{rid}:12h"
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"{'[24h]' if period == '24h' else '24h'}",
                callback_data=f"rgn:rpt:{rid}:24h"
            ),
            InlineKeyboardButton(
                text=f"{'[3d]' if period == '3d' else '3d'}",
                callback_data=f"rgn:rpt:{rid}:3d"
            ),
            InlineKeyboardButton(
                text=f"{'[7d]' if period == '7d' else '7d'}",
                callback_data=f"rgn:rpt:{rid}:7d"
            ),
        ],
        [InlineKeyboardButton(text="👥 Top Users", callback_data=f"rgn:users:{rid}:0")],
        [InlineKeyboardButton(text="<< Back to Region", callback_data=f"rgn:view:{rid}")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def region_top_users_keyboard(region_id: UUID, page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Build inline keyboard for region top users view with pagination."""
    rid = str(region_id)
    buttons = []

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"rgn:users:{rid}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="rgn:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"rgn:users:{rid}:{page + 1}"))
        buttons.append(nav_row)

    # Back button
    buttons.append([InlineKeyboardButton(text="<< Back to Region", callback_data=f"rgn:view:{rid}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def region_action_result_keyboard(region_id: UUID) -> InlineKeyboardMarkup:
    """Build inline keyboard after region action (enable/disable)."""
    rid = str(region_id)
    buttons = [
        [InlineKeyboardButton(text="🔄 Refresh Region", callback_data=f"rgn:view:{rid}")],
        [InlineKeyboardButton(text="<< Back to Regions", callback_data="rgn:list:0")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
