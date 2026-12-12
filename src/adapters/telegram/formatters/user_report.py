from uuid import UUID
from model.repr.data import convert_size_readable
from ..services.traffic_report_service import UserTrafficReport


class UserReportFormatter:
    """Formatters for user-specific traffic report display."""

    SERVERS_PER_PAGE = 5

    @classmethod
    def format_period_selection(cls, uid: UUID) -> str:
        """Format period selection prompt."""
        return (
            f"<b>Select time period for user report</b>\n"
            f"User: <code>{uid}</code>"
        )

    @classmethod
    def format_summary(cls, report: UserTrafficReport) -> str:
        """Format summary view with user totals."""
        # Count bridge vs non-bridge servers
        bridge_count = sum(1 for s in report.server_stats if s.is_bridge)
        regular_count = len(report.server_stats) - bridge_count

        lines = [
            f"<b>User Traffic Report - Last {report.period_label}</b>",
            f"User: <code>{report.user_uuid}</code>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "",
            f"<b>Total:</b> {convert_size_readable(report.total_traffic)}",
            f" ⬆ Up: {convert_size_readable(report.total_uplink)}",
            f" ⬇ Down: {convert_size_readable(report.total_downlink)}",
        ]

        # Show bridge traffic separately if any exists
        if report.bridge_traffic > 0:
            lines.extend([
                "",
                f"<b>🌉 Bridge Traffic (not counted):</b> {convert_size_readable(report.bridge_traffic)}",
            ])

        server_text = f"<b>Servers used:</b> {regular_count}"
        if bridge_count > 0:
            server_text += f" + {bridge_count} bridges"

        lines.extend(["", server_text])

        return "\n".join(lines)

    @classmethod
    def format_servers_page(cls, report: UserTrafficReport, page: int) -> tuple[str, int]:
        """
        Format servers page with pagination.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        total = len(report.server_stats)
        total_pages = max(1, (total + cls.SERVERS_PER_PAGE - 1) // cls.SERVERS_PER_PAGE)
        start = page * cls.SERVERS_PER_PAGE
        end = min(start + cls.SERVERS_PER_PAGE, total)

        lines = [
            f"<b>Server Traffic - Last {report.period_label}</b>",
            f"User: <code>{report.user_uuid}</code>",
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"Showing {start + 1}-{end} of {total}",
            ""
        ]

        if not report.server_stats:
            lines.append("(no traffic data)")
        else:
            for srv in report.server_stats[start:end]:
                total_traffic = convert_size_readable(srv.total_traffic)
                up = convert_size_readable(srv.total_uplink)
                down = convert_size_readable(srv.total_downlink)
                # Add bridge indicator
                bridge_tag = " 🌉" if srv.is_bridge else ""
                lines.append(f"<b>{srv.domain}</b>{bridge_tag}")
                lines.append(f"<code>{srv.server_id}</code>")
                lines.append(f"  {total_traffic} (⬆{up} | ⬇{down})")
                lines.append("")

        return "\n".join(lines), total_pages

    @classmethod
    def format_error(cls, uid: UUID) -> str:
        """Format error message."""
        return (
            f"Unable to generate traffic report for user.\n"
            f"<code>{uid}</code>"
        )
