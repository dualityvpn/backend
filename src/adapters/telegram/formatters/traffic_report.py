from model.repr.data import convert_size_readable
from ..services.traffic_report_service import TrafficReport


class TrafficReportFormatter:
    """Formatters for traffic report display."""

    SERVERS_PER_PAGE = 5
    USERS_PER_PAGE = 10

    @classmethod
    def format_summary(cls, report: TrafficReport) -> str:
        """Format summary view with totals and navigation hints."""
        # Count bridge vs non-bridge servers
        bridge_count = sum(1 for s in report.server_stats if s.is_bridge)
        regular_count = len(report.server_stats) - bridge_count

        lines = [
            f"<b>📊 Traffic Report - Last {report.period_label}</b>",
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
                f" ⬆ Up: {convert_size_readable(report.bridge_uplink)}",
                f" ⬇ Down: {convert_size_readable(report.bridge_downlink)}",
            ])

        server_text = f"🖥 <b>Servers:</b> {regular_count} active"
        if bridge_count > 0:
            server_text += f" + {bridge_count} bridges"

        lines.extend([
            "",
            server_text,
            f"👥 <b>Users:</b> {len(report.top_users)} in top"
        ])

        return "\n".join(lines)

    @classmethod
    def format_servers_page(cls, report: TrafficReport, page: int) -> tuple[str, int]:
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
            f"<b>🖥 Server Traffic - Last {report.period_label} ({start + 1}-{end})</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            ""
        ]

        if not report.server_stats:
            lines.append("(no data)")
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
    def format_users_page(cls, report: TrafficReport, page: int) -> tuple[str, int]:
        """
        Format users page with pagination.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        total = len(report.top_users)
        total_pages = max(1, (total + cls.USERS_PER_PAGE - 1) // cls.USERS_PER_PAGE)
        start = page * cls.USERS_PER_PAGE
        end = min(start + cls.USERS_PER_PAGE, total)

        lines = [
            f"<b>👥 Top Users - Last {report.period_label} ({start + 1}-{end})</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            ""
        ]

        if not report.top_users:
            lines.append("(no data)")
        else:
            for idx, user in enumerate(report.top_users[start:end], start + 1):
                total_traffic = convert_size_readable(user.total_traffic)
                up = convert_size_readable(user.total_uplink)
                down = convert_size_readable(user.total_downlink)
                lines.append(f"{idx}. <code>{user.duality_id}</code>")
                lines.append(f"   {total_traffic} (⬆{up} | ⬇{down})")

        return "\n".join(lines), total_pages

    @classmethod
    def format_error(cls) -> str:
        """Format error message when report cannot be generated."""
        return "Unable to generate traffic report. Please try again later."

    @classmethod
    def format_period_selection(cls) -> str:
        """Format message for period selection."""
        return "<b>Select time period for traffic report:</b>"
