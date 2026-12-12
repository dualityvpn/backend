"""Formatters for server admin display."""
from html import escape
from typing import Optional
from uuid import UUID

from model.repr.data import convert_size_readable
from model.vpn.server import VPNServer
from model.vpn.status import ServerStatus
from ..services.traffic_report_service import ServerTrafficStats, UserTrafficStats


SERVERS_PER_PAGE = 5
USERS_PER_PAGE = 10


class ServerAdminFormatter:
    """Formatters for server admin display."""

    _GREEN = "🟢"
    _RED = "🔴"
    _YELLOW = "🟡"

    @classmethod
    def _get_server_domain(cls, server: VPNServer) -> str:
        """Extract domain name from server."""
        return getattr(server.server, 'domain_name', None) or str(server.uuid)[:8]

    @classmethod
    def _get_status_icon(cls, server: VPNServer, health: Optional[ServerStatus] = None) -> str:
        """Get status icon based on availability and health."""
        if not server.is_available:
            return cls._RED
        if health and not health.healthy:
            return cls._YELLOW
        return cls._GREEN

    @classmethod
    def format_server_list_header(cls, total: int, start: int, end: int) -> str:
        """Format servers list header."""
        if total == 0:
            return (
                "<b>🖥 Servers</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                "No servers found."
            )
        return (
            f"<b>🖥 Servers ({start + 1}-{end} of {total})</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "Select a server to view details:"
        )

    @classmethod
    def get_server_button_text(
        cls,
        server: VPNServer,
        health: Optional[ServerStatus] = None
    ) -> str:
        """Get button text for a server in the list."""
        icon = cls._get_status_icon(server, health)
        domain = cls._get_server_domain(server)
        # Truncate domain if too long
        if len(domain) > 20:
            domain = domain[:17] + "..."
        country = server.country_code or "—"
        bridge_type = "Bridge" if server.is_bridge else "Egress"
        premium = "💎" if server.is_premium else ""

        return f"{icon} {domain} | {country} | {bridge_type}{' ' + premium if premium else ''}"

    @classmethod
    def format_server_details(
        cls,
        server: VPNServer,
        health: Optional[ServerStatus] = None,
        cached_usage: Optional[dict] = None,
        traffic: Optional[ServerTrafficStats] = None
    ) -> str:
        """Format detailed server view."""
        domain = escape(cls._get_server_domain(server))
        icon = cls._get_status_icon(server, health)
        status = "Enabled" if server.is_available else "Disabled"
        status_icon = cls._GREEN if server.is_available else cls._RED

        lines = [
            f"<b>🖥 Server Details</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"<code>{server.uuid}</code>",
            "",
            f"🌐 <b>Domain:</b> {domain}",
            f"📍 <b>Country:</b> {server.country_code or '—'}",
            f"🔧 <b>Protocol:</b> {server.protocol.value}",
            f"💎 <b>Premium:</b> {'Yes' if server.is_premium else 'No'}",
            f"🌉 <b>Bridge:</b> {'Yes' if server.is_bridge else 'No'}",
            f"{status_icon} <b>Status:</b> {status}",
            f"🚀 <b>Deployed:</b> {'Yes' if server.is_deployed else 'No'}",
        ]

        # Health section
        if health:
            health_icon = cls._GREEN if health.healthy else cls._RED
            latency = f"{health.latency}ms" if health.latency else "—"
            lines.extend([
                "",
                f"<b>📡 Health:</b>",
                f"  {health_icon} {'Online' if health.healthy else 'Offline'}",
                f"  🏓 Latency: {latency}",
            ])

        # Cached usage (real-time)
        if cached_usage:
            try:
                inbound = cached_usage.get("usage", {}).get("inbound", {})
                uplink = convert_size_readable(inbound.get("uplink", 0))
                downlink = convert_size_readable(inbound.get("downlink", 0))
                lines.extend([
                    "",
                    f"<b>📊 Live Traffic:</b>",
                    f"  ⬆ Upload: {uplink}",
                    f"  ⬇ Download: {downlink}",
                ])
            except (KeyError, TypeError):
                pass

        # Historical traffic (24h)
        if traffic:
            total = convert_size_readable(traffic.total_traffic)
            up = convert_size_readable(traffic.total_uplink)
            down = convert_size_readable(traffic.total_downlink)
            lines.extend([
                "",
                f"<b>📈 Traffic (24h):</b>",
                f"  Total: {total}",
                f"  ⬆ {up} | ⬇ {down}",
            ])

        return "\n".join(lines)

    @classmethod
    def format_server_top_users_page(
        cls,
        users: list[UserTrafficStats],
        server_id: UUID,
        page: int,
        period_label: str = "24h"
    ) -> tuple[str, int]:
        """
        Format top users page for a server with pagination.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        total = len(users)
        total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)
        start = page * USERS_PER_PAGE
        end = min(start + USERS_PER_PAGE, total)

        lines = [
            f"<b>👥 Top Users - Server {str(server_id)[:8]} ({period_label})</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            ""
        ]

        if not users:
            lines.append("No traffic data available.")
        else:
            for idx, user in enumerate(users[start:end], start + 1):
                total_traffic = convert_size_readable(user.total_traffic)
                up = convert_size_readable(user.total_uplink)
                down = convert_size_readable(user.total_downlink)
                lines.append(f"{idx}. <code>{user.duality_id}</code>")
                lines.append(f"   {total_traffic} (⬆{up} | ⬇{down})")

        return "\n".join(lines), total_pages

    @classmethod
    def format_server_traffic(
        cls,
        server: VPNServer,
        traffic: Optional[ServerTrafficStats],
        period_label: str = "24h"
    ) -> str:
        """Format server traffic summary."""
        domain = escape(cls._get_server_domain(server))

        if not traffic:
            return (
                f"<b>📊 Traffic - {domain} ({period_label})</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                "No traffic data available."
            )

        total = convert_size_readable(traffic.total_traffic)
        up = convert_size_readable(traffic.total_uplink)
        down = convert_size_readable(traffic.total_downlink)

        return (
            f"<b>📊 Traffic - {domain} ({period_label})</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"<b>Total:</b> {total}\n"
            f"  ⬆ Upload: {up}\n"
            f"  ⬇ Download: {down}"
        )

    @classmethod
    def format_action_result(cls, success: bool, message: str) -> str:
        """Format action result message."""
        icon = "✅" if success else "❌"
        return f"{icon} {message}"

    @classmethod
    def format_server_health(
        cls,
        server: VPNServer,
        health: Optional[ServerStatus],
        cached_usage: Optional[dict] = None
    ) -> str:
        """Format server health details."""
        domain = escape(cls._get_server_domain(server))

        lines = [
            f"<b>📡 Health - {domain}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"<code>{server.uuid}</code>",
            ""
        ]

        if not health:
            lines.append("Health data not available.")
            return "\n".join(lines)

        health_icon = cls._GREEN if health.healthy else cls._RED
        status = "Online" if health.healthy else "Offline"
        latency = f"{health.latency}ms" if health.latency else "—"

        lines.extend([
            f"{health_icon} <b>Status:</b> {status}",
            f"🏓 <b>Latency:</b> {latency}",
            f"🤖 <b>Host:</b> {escape(health.host or '—')}",
        ])

        if cached_usage:
            try:
                inbound = cached_usage.get("usage", {}).get("inbound", {})
                uplink = convert_size_readable(inbound.get("uplink", 0))
                downlink = convert_size_readable(inbound.get("downlink", 0))
                lines.extend([
                    "",
                    f"<b>📊 Live Traffic:</b>",
                    f"  ⬆ Upload: {uplink}",
                    f"  ⬇ Download: {downlink}",
                ])
            except (KeyError, TypeError):
                pass

        return "\n".join(lines)

    @classmethod
    def format_reports_menu(cls, server: VPNServer) -> str:
        """Format server reports menu text."""
        domain = escape(cls._get_server_domain(server))
        return (
            f"<b>📊 Reports - {domain}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<code>{server.uuid}</code>\n\n"
            "Select a time period:"
        )
