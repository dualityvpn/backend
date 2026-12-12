from aiogram import F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from .base import create_router
from ..services.traffic_report_service import TrafficReportService, TrafficReport
from ..formatters.traffic_report import TrafficReportFormatter
from ..keyboards.traffic_report import (
    time_period_keyboard,
    summary_keyboard,
    servers_keyboard,
    users_keyboard,
    PERIOD_MAP
)


router = create_router()

# Simple in-memory cache for report navigation
# Key: chat_id, Value: TrafficReport
_report_cache: dict[int, TrafficReport] = {}


@router.message(Command("data_report"))
async def cmd_data_report(message: Message) -> None:
    """Handle /data_report command - show time period selection."""
    await message.answer(
        TrafficReportFormatter.format_period_selection(),
        parse_mode="HTML",
        reply_markup=time_period_keyboard()
    )


@router.callback_query(F.data == "report:select")
async def on_report_select(cb: CallbackQuery) -> None:
    """Handle back to period selection."""
    await cb.message.edit_text(
        TrafficReportFormatter.format_period_selection(),
        parse_mode="HTML",
        reply_markup=time_period_keyboard()
    )
    await cb.answer()


@router.callback_query(F.data == "report:noop")
async def on_report_noop(cb: CallbackQuery) -> None:
    """Handle noop callback (pagination indicator)."""
    await cb.answer()


@router.callback_query(F.data == "report:summary")
async def on_report_summary(cb: CallbackQuery) -> None:
    """Show summary view from cache."""
    report = _report_cache.get(cb.message.chat.id)
    if not report:
        await cb.answer("Report expired. Please select period again.", show_alert=True)
        await cb.message.edit_text(
            TrafficReportFormatter.format_period_selection(),
            parse_mode="HTML",
            reply_markup=time_period_keyboard()
        )
        return

    await cb.message.edit_text(
        TrafficReportFormatter.format_summary(report),
        parse_mode="HTML",
        reply_markup=summary_keyboard()
    )
    await cb.answer()


@router.callback_query(F.data.startswith("report:servers:"))
async def on_report_servers(cb: CallbackQuery) -> None:
    """Show servers page with pagination."""
    report = _report_cache.get(cb.message.chat.id)
    if not report:
        await cb.answer("Report expired. Please select period again.", show_alert=True)
        await cb.message.edit_text(
            TrafficReportFormatter.format_period_selection(),
            parse_mode="HTML",
            reply_markup=time_period_keyboard()
        )
        return

    try:
        page = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        page = 0

    text, total_pages = TrafficReportFormatter.format_servers_page(report, page)
    await cb.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=servers_keyboard(page, total_pages)
    )
    await cb.answer()


@router.callback_query(F.data.startswith("report:users:"))
async def on_report_users(cb: CallbackQuery) -> None:
    """Show users page with pagination."""
    report = _report_cache.get(cb.message.chat.id)
    if not report:
        await cb.answer("Report expired. Please select period again.", show_alert=True)
        await cb.message.edit_text(
            TrafficReportFormatter.format_period_selection(),
            parse_mode="HTML",
            reply_markup=time_period_keyboard()
        )
        return

    try:
        page = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        page = 0

    text, total_pages = TrafficReportFormatter.format_users_page(report, page)
    await cb.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=users_keyboard(page, total_pages)
    )
    await cb.answer()


@router.callback_query(F.data.startswith("report:"))
async def on_report_period(cb: CallbackQuery) -> None:
    """Handle time period selection - fetch report and show Summary."""
    period_str = cb.data.split(":", 1)[1]

    # Skip already handled callbacks
    if period_str in ("select", "summary", "noop") or period_str.startswith("users:") or period_str.startswith("servers:"):
        return

    hours = PERIOD_MAP.get(period_str)
    if hours is None:
        await cb.answer("Invalid time period", show_alert=True)
        return

    # Show loading state
    await cb.message.edit_text(
        f"⏳ Generating report for last {period_str}...",
        parse_mode="HTML"
    )

    try:
        report = await TrafficReportService.get_traffic_report(
            period_hours=hours,
            period_label=period_str
        )

        if report is None:
            await cb.message.edit_text(
                TrafficReportFormatter.format_error(),
                parse_mode="HTML",
                reply_markup=time_period_keyboard()
            )
            await cb.answer("Failed to generate report", show_alert=True)
            return

        # Cache the report for navigation
        _report_cache[cb.message.chat.id] = report

        # Show summary view
        await cb.message.edit_text(
            TrafficReportFormatter.format_summary(report),
            parse_mode="HTML",
            reply_markup=summary_keyboard()
        )
        await cb.answer()

    except Exception as e:
        await cb.message.edit_text(
            f"Error generating report: {str(e)[:100]}",
            parse_mode="HTML",
            reply_markup=time_period_keyboard()
        )
        await cb.answer("Error occurred", show_alert=True)
