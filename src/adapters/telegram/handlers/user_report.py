from uuid import UUID
from aiogram import F
from aiogram.types import CallbackQuery
from .base import create_router
from ..services.traffic_report_service import TrafficReportService, UserTrafficReport
from ..formatters.user_report import UserReportFormatter
from ..keyboards.user_report import (
    user_report_period_keyboard,
    user_report_summary_keyboard,
    user_report_servers_keyboard,
    PERIOD_MAP
)
from ..keyboards.user_actions import user_actions_kb
from ..formatters.user_info import UserInfoFormatter


router = create_router()

# Cache: (chat_id, user_uuid) -> UserTrafficReport
_user_report_cache: dict[tuple[int, UUID], UserTrafficReport] = {}


@router.callback_query(F.data.startswith("ur-sel:"))
async def on_user_report_select(cb: CallbackQuery) -> None:
    """Handle Data Report button - show period selection."""
    try:
        uid = UUID(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Invalid user ID", show_alert=True)
        return

    await cb.message.edit_text(
        UserReportFormatter.format_period_selection(uid),
        parse_mode="HTML",
        reply_markup=user_report_period_keyboard(uid)
    )
    await cb.answer()


@router.callback_query(F.data == "ur-noop")
async def on_user_report_noop(cb: CallbackQuery) -> None:
    """Handle noop callback (pagination indicator)."""
    await cb.answer()


@router.callback_query(F.data.startswith("ur-back:"))
async def on_user_report_back(cb: CallbackQuery) -> None:
    """Handle back to user actions menu."""
    try:
        uid = UUID(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Invalid user ID", show_alert=True)
        return

    await cb.message.edit_text(
        UserInfoFormatter.format_user_actions_title(uid),
        parse_mode="HTML",
        reply_markup=user_actions_kb(uid)
    )
    await cb.answer()


@router.callback_query(F.data.startswith("ur-sum:"))
async def on_user_report_summary(cb: CallbackQuery) -> None:
    """Show summary view from cache."""
    try:
        uid = UUID(cb.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("Invalid user ID", show_alert=True)
        return

    cache_key = (cb.message.chat.id, uid)
    report = _user_report_cache.get(cache_key)
    if not report:
        await cb.answer("Report expired. Please select period again.", show_alert=True)
        await cb.message.edit_text(
            UserReportFormatter.format_period_selection(uid),
            parse_mode="HTML",
            reply_markup=user_report_period_keyboard(uid)
        )
        return

    await cb.message.edit_text(
        UserReportFormatter.format_summary(report),
        parse_mode="HTML",
        reply_markup=user_report_summary_keyboard(uid)
    )
    await cb.answer()


@router.callback_query(F.data.startswith("ur-srv:"))
async def on_user_report_servers(cb: CallbackQuery) -> None:
    """Show servers page with pagination."""
    parts = cb.data.split(":")
    if len(parts) < 3:
        await cb.answer("Invalid callback", show_alert=True)
        return

    try:
        uid = UUID(parts[1])
        page = int(parts[2])
    except (ValueError, IndexError):
        await cb.answer("Invalid parameters", show_alert=True)
        return

    cache_key = (cb.message.chat.id, uid)
    report = _user_report_cache.get(cache_key)
    if not report:
        await cb.answer("Report expired. Please select period again.", show_alert=True)
        await cb.message.edit_text(
            UserReportFormatter.format_period_selection(uid),
            parse_mode="HTML",
            reply_markup=user_report_period_keyboard(uid)
        )
        return

    text, total_pages = UserReportFormatter.format_servers_page(report, page)
    await cb.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=user_report_servers_keyboard(uid, page, total_pages)
    )
    await cb.answer()


@router.callback_query(F.data.startswith("ur:"))
async def on_user_report_period(cb: CallbackQuery) -> None:
    """Handle period selection - fetch report and show summary."""
    parts = cb.data.split(":")
    if len(parts) < 3:
        await cb.answer("Invalid callback", show_alert=True)
        return

    try:
        uid = UUID(parts[1])
        period_str = parts[2]
    except (ValueError, IndexError):
        await cb.answer("Invalid parameters", show_alert=True)
        return

    hours = PERIOD_MAP.get(period_str)
    if hours is None:
        await cb.answer("Invalid time period", show_alert=True)
        return

    await cb.message.edit_text(
        f"Generating report for user...\n<code>{uid}</code>\nPeriod: {period_str}",
        parse_mode="HTML"
    )

    try:
        report = await TrafficReportService.get_user_traffic_report(
            user_uuid=uid,
            period_hours=hours,
            period_label=period_str
        )

        if report is None:
            await cb.message.edit_text(
                UserReportFormatter.format_error(uid),
                parse_mode="HTML",
                reply_markup=user_report_period_keyboard(uid)
            )
            await cb.answer("Failed to generate report", show_alert=True)
            return

        cache_key = (cb.message.chat.id, uid)
        _user_report_cache[cache_key] = report

        await cb.message.edit_text(
            UserReportFormatter.format_summary(report),
            parse_mode="HTML",
            reply_markup=user_report_summary_keyboard(uid)
        )
        await cb.answer()

    except Exception as e:
        await cb.message.edit_text(
            f"Error generating report: {str(e)[:100]}",
            parse_mode="HTML",
            reply_markup=user_report_period_keyboard(uid)
        )
        await cb.answer("Error occurred", show_alert=True)
