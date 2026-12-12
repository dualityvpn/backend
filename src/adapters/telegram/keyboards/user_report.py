from uuid import UUID
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from .traffic_report import PERIOD_MAP


def user_report_period_keyboard(uid: UUID) -> InlineKeyboardMarkup:
    """Period selection keyboard with embedded user UUID."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="1h", callback_data=f"ur:{uid}:1h"),
            InlineKeyboardButton(text="3h", callback_data=f"ur:{uid}:3h"),
            InlineKeyboardButton(text="12h", callback_data=f"ur:{uid}:12h"),
        ],
        [
            InlineKeyboardButton(text="24h", callback_data=f"ur:{uid}:24h"),
            InlineKeyboardButton(text="3d", callback_data=f"ur:{uid}:3d"),
            InlineKeyboardButton(text="7d", callback_data=f"ur:{uid}:7d"),
        ],
        [
            InlineKeyboardButton(text="30d", callback_data=f"ur:{uid}:30d"),
        ],
        [
            InlineKeyboardButton(text="<< Back to User", callback_data=f"ur-back:{uid}"),
        ],
    ])


def user_report_summary_keyboard(uid: UUID) -> InlineKeyboardMarkup:
    """Summary view keyboard with navigation options."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Servers", callback_data=f"ur-srv:{uid}:0"),
        ],
        [
            InlineKeyboardButton(text="<< Period", callback_data=f"ur-sel:{uid}"),
            InlineKeyboardButton(text="<< User Menu", callback_data=f"ur-back:{uid}"),
        ],
    ])


def user_report_servers_keyboard(uid: UUID, page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Servers view keyboard with pagination."""
    buttons = []

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(
                text="<< Prev",
                callback_data=f"ur-srv:{uid}:{page - 1}"
            ))
        nav_row.append(InlineKeyboardButton(
            text=f"{page + 1}/{total_pages}",
            callback_data="ur-noop"
        ))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(
                text="Next >>",
                callback_data=f"ur-srv:{uid}:{page + 1}"
            ))
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="<< Summary", callback_data=f"ur-sum:{uid}"),
        InlineKeyboardButton(text="<< User Menu", callback_data=f"ur-back:{uid}"),
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)
