from uuid import UUID
from aiogram import F, Router
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from .base import create_router, DualityTelegramOfficer


router = create_router()


@router.message(F.forward_origin)
async def on_forwarded(message: Message) -> None:
    # if message.forward_from.id != int(Settings.TELEGRAM_HERALD_TOKEN.split(":")[0]):
    #     await message.reply("I can work only with messages from myself.")
    #     return

    text = message.text or ""
    m = DualityTelegramOfficer.UUID_RE.search(text)
    if not m:
        await message.reply("Unknown entity")
        return

    try:
        uid = UUID(m.group(0))
    except ValueError:
        await message.reply(f"Invalid uuid")
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔍 Enter user context menu", callback_data=f"stats:{uid}")],
        ]
    )
    await message.reply(
        "Entity detected \n",
        reply_markup=kb
    )