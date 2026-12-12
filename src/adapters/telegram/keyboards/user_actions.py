from uuid import UUID
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from model.traffic.catalogue import available_packages


def user_actions_kb(uid: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Stats", callback_data=f"stats:{uid}")],
            [InlineKeyboardButton(text="📈 Data Report", callback_data=f"ur-sel:{uid}")],
            [
                InlineKeyboardButton(text="🕊 Remove limits", callback_data=f"remove-limits:{uid}"),
                InlineKeyboardButton(text="♻️ Reset usage", callback_data=f"reset-usage:{uid}"),
            ],
            [
                InlineKeyboardButton(text="📦 Add package", callback_data=f"add-pack:{uid}"),
                InlineKeyboardButton(text="📦 Extend package", callback_data=f"ext-pack:{uid}"),
            ],
            [
                InlineKeyboardButton(text="🔒 Suspend", callback_data=f"suspend:{uid}"),
                InlineKeyboardButton(text="🔓 Unsuspend", callback_data=f"unsuspend:{uid}"),
            ],
        ]
    )


def build_package_kb(uid: UUID, action: str) -> InlineKeyboardMarkup:
    MAX_CB_LEN = 64  # Telegram max callback data length
    rows: list[list[InlineKeyboardButton]] = []
    for package in available_packages():
        cb = f"{action}:{uid}:{package.id.name}"
        if len(cb.encode()) > MAX_CB_LEN:
            raise ValueError(f"callback_data too long: {cb!r}")
        rows.append([InlineKeyboardButton(text=package.readable(), callback_data=cb)])
    rows.append(
        [InlineKeyboardButton(text="⬅️ to stats", callback_data=f"stats:{uid}")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)