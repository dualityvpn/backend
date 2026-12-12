from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


PERIOD_MAP = {
    "1h": 1,
    "3h": 3,
    "12h": 12,
    "24h": 24,
    "3d": 72,
    "7d": 168,
    "30d": 720,
}


def time_period_keyboard() -> InlineKeyboardMarkup:
    """Build inline keyboard for time period selection."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="1h", callback_data="report:1h"),
            InlineKeyboardButton(text="3h", callback_data="report:3h"),
            InlineKeyboardButton(text="12h", callback_data="report:12h"),
        ],
        [
            InlineKeyboardButton(text="24h", callback_data="report:24h"),
            InlineKeyboardButton(text="3d", callback_data="report:3d"),
            InlineKeyboardButton(text="7d", callback_data="report:7d"),
        ],
        [
            InlineKeyboardButton(text="30d", callback_data="report:30d"),
        ],
    ])


def back_to_period_keyboard() -> InlineKeyboardMarkup:
    """Keyboard with back button to period selection."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="<< Select Period", callback_data="report:select")]
    ])


def summary_keyboard() -> InlineKeyboardMarkup:
    """Keyboard for summary view with navigation to details."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🖥 Servers", callback_data="report:servers:0"),
            InlineKeyboardButton(text="👥 Top Users", callback_data="report:users:0"),
        ],
        [
            InlineKeyboardButton(text="<< Period", callback_data="report:select"),
        ],
    ])


def servers_keyboard(page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Keyboard for servers view with pagination."""
    buttons = []

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"report:servers:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="report:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"report:servers:{page + 1}"))
        buttons.append(nav_row)

    # Back to summary
    buttons.append([InlineKeyboardButton(text="<< Summary", callback_data="report:summary")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def users_keyboard(page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Keyboard for users view with pagination."""
    buttons = []

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="<< Prev", callback_data=f"report:users:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="report:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next >>", callback_data=f"report:users:{page + 1}"))
        buttons.append(nav_row)

    # Back to summary
    buttons.append([InlineKeyboardButton(text="<< Summary", callback_data="report:summary")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)
