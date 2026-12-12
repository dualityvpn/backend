from uuid import UUID
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery
from aiogram.exceptions import TelegramBadRequest
from interfaces import UserTrafficInterface
from model.account import UserAccount
from model.repr.data import convert_size_readable
from model.traffic.catalogue import package_factory
from model.traffic.package import PackageID
from usecases.api.auth.base import BaseAuthUseCase
from .base import create_router
from ..keyboards.user_actions import user_actions_kb, build_package_kb
from ..formatters.user_info import UserInfoFormatter


router = create_router()


@router.message(Command("user"))
async def cmd_user(message: Message, command: CommandObject) -> None:
    if not command.args:
        await message.answer("⚠️ Provide UUID: /user <uuid> or /user <email>")
        return
    data = command.args.strip()
    uid: UUID | None = None
    email: str | None = None
    try:
        uid = UUID(data)
    except ValueError:
        if "@" in data:
            email = data.strip()
        else:
            await message.answer("❌ Invalid UUID or email format")
            return

    if email:
        user: UserAccount | None = await BaseAuthUseCase.find_user_by_email(email)
        if not user:
            await message.answer("❌ User not found by email")
            return
        uid: UUID = user.uuid

    if not uid:
        await message.answer("❌ User not found provided data")
        return

    try:
        if not await UserTrafficInterface(uid).info():
            await message.answer("❌ No traffic info for user found")
            return
    except Exception as e:
        await message.answer(f"❌ User Not Found: {str(e)}")
        return

    await message.answer(
        UserInfoFormatter.format_user_actions_title(uid),
        parse_mode="HTML",
        reply_markup=user_actions_kb(uid)
    )


@router.callback_query(F.data.startswith("suspend:"))
async def on_suspend(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    interface = UserTrafficInterface(uid)
    if await interface.is_suspended():
        await cb.answer("Already suspended", show_alert=True)
        return

    await UserTrafficInterface(uid).suspend()

    await cb.message.edit_text(
        f"🔒 User {uid} suspended.\n",
        reply_markup=user_actions_kb(uid)
    )
    await cb.answer("User suspended", show_alert=True)


@router.callback_query(F.data.startswith("unsuspend:"))
async def on_unsuspend(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    interface = UserTrafficInterface(uid)
    if not await interface.is_suspended():
        await cb.answer("Is not suspended!", show_alert=True)
        return

    await UserTrafficInterface(uid).unsuspend()

    await cb.message.edit_text(
        f"🔓 User {uid} unsuspended.\nDon't forget to reset usage if needed.",
        reply_markup=user_actions_kb(uid)
    )
    await cb.answer("User unsuspended\n", show_alert=True)


@router.callback_query(F.data.startswith("remove-limits:"))
async def on_remove_limits(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    interface = UserTrafficInterface(uid)
    await interface.set_unlimited()

    await cb.message.edit_text(
        f"🦅 limits removed for {uid}.\n",
        reply_markup=user_actions_kb(uid)
    )
    await cb.answer("Limits removed", show_alert=True)


@router.callback_query(F.data.startswith("add-pack:"))
async def on_add_package(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    kb = build_package_kb(uid, "add")
    try:
        await cb.message.edit_text(f"🦅 Choose package for {uid}.", reply_markup=kb)
    except Exception:
        await cb.answer("Unable to add package right now.", show_alert=True)


@router.callback_query(F.data.startswith("ext-pack:"))
async def on_extend_package(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    kb = build_package_kb(uid, "ext")
    try:
        await cb.message.edit_text(f"🦅 Choose package to extend for {uid}.", reply_markup=kb)
    except Exception:
        await cb.answer("Unable to extend package right now.", show_alert=True)


@router.callback_query(F.data.startswith("add:"))
async def on_assign_package(cb: CallbackQuery) -> None:
    args = cb.data.split(":")
    uid_str = args[1]
    package_id = args[2]
    try:
        uid = UUID(uid_str)
        package_id_validated = PackageID.__members__.get(package_id)
        if not package_id_validated:
            raise ValueError("Unknown package")
        package = package_factory(package_id=package_id_validated)
    except ValueError:
        await cb.answer("❌ Invalid UUID or package", show_alert=True)
        return
    interface = UserTrafficInterface(uid)
    await interface.add_package(package, as_new=True, override_lifetime=True)
    current_limit = await interface.current_limit()
    await cb.message.edit_text(
        f"Package added:\n{package.readable()}\n"
        f"current limit is: {convert_size_readable(current_limit)}\n",
        reply_markup=user_actions_kb(uid)
    )


@router.callback_query(F.data.startswith("ext:"))
async def on_extend_package_action(cb: CallbackQuery) -> None:
    args = cb.data.split(":")
    uid_str = args[1]
    package_id = args[2]
    try:
        uid = UUID(uid_str)
        package_id_validated = PackageID.__members__.get(package_id)
        if not package_id_validated:
            raise ValueError("Unknown package")
        package = package_factory(package_id=package_id_validated)
    except ValueError:
        await cb.answer("❌ Invalid UUID or package", show_alert=True)
        return
    interface = UserTrafficInterface(uid)
    await interface.add_package(package, as_new=False, override_lifetime=True)
    current_limit = await interface.current_limit()
    await cb.message.edit_text(
        f"Package extended:\n{package.readable()}\n"
        f"current limit is: {convert_size_readable(current_limit)}\n",
        reply_markup=user_actions_kb(uid)
    )


@router.callback_query(F.data.startswith("stats:"))
async def on_stats(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("❌ Invalid UUID", show_alert=True)
        return

    try:
        interface = UserTrafficInterface(uid)
        info = await interface.info()
    except Exception:
        await cb.answer(f"User not found: {str(uid)}", show_alert=True)
        return

    try:
        await cb.message.edit_text(
            UserInfoFormatter.format_user_stats(uid, info),
            reply_markup=user_actions_kb(uid)
        )
    except TelegramBadRequest:
        await cb.answer("😎 Same stats, nothing changed.", show_alert=True)


@router.callback_query(F.data.startswith("reset-usage:"))
async def on_reset_usage(cb: CallbackQuery) -> None:
    uid_str = cb.data.split(":", 1)[1]
    try:
        uid = UUID(uid_str)
    except ValueError:
        await cb.answer("Invalid UUID", show_alert=True)
        return

    interface = UserTrafficInterface(uid)
    previous_usage = await interface.total_used() or 0
    await interface.reset_traffic()
    current_usage = await interface.total_used() or 0
    current_limit = await interface.current_limit()

    message = f"📊 Usage reset for {uid} ({convert_size_readable(previous_usage)}):\n"
    if current_usage:
        readable_usage = convert_size_readable(current_usage)
        message += readable_usage
    if current_limit is not None:
        message += "\n"
        message += f"/{convert_size_readable(current_limit)}"

    try:
        await cb.message.edit_text(
            message,
            reply_markup=user_actions_kb(uid)
        )
    except Exception:
        pass
    await cb.answer("Usage reset", show_alert=True)