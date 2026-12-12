"""Formatters for region admin display."""
from html import escape
from typing import Optional
from uuid import UUID

from model.repr.data import convert_size_readable
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer
from model.vpn.status import ServerStatus
from ..services.traffic_report_service import UserTrafficStats


REGIONS_PER_PAGE = 5
SERVERS_PER_PAGE = 5
USERS_PER_PAGE = 10

# Country code to flag emoji mapping
COUNTRY_FLAGS = {
    "DE": "🇩🇪", "US": "🇺🇸", "NL": "🇳🇱", "GB": "🇬🇧", "UK": "🇬🇧",
    "FR": "🇫🇷", "CA": "🇨🇦", "AU": "🇦🇺", "JP": "🇯🇵", "SG": "🇸🇬",
    "KR": "🇰🇷", "IN": "🇮🇳", "BR": "🇧🇷", "RU": "🇷🇺", "IT": "🇮🇹",
    "ES": "🇪🇸", "PL": "🇵🇱", "SE": "🇸🇪", "CH": "🇨🇭", "AT": "🇦🇹",
    "FI": "🇫🇮", "NO": "🇳🇴", "DK": "🇩🇰", "IE": "🇮🇪", "TR": "🇹🇷",
    "IR": "🇮🇷", "HK": "🇭🇰", "TW": "🇹🇼", "MY": "🇲🇾", "TH": "🇹🇭",
}


class RegionAdminFormatter:
    """Formatters for region admin display."""

    _GREEN = "🟢"
    _RED = "🔴"

    @classmethod
    def _get_flag(cls, country_code: str) -> str:
        """Get flag emoji for country code."""
        return COUNTRY_FLAGS.get(country_code.upper(), "🌍")

    @classmethod
    def format_region_list_header(cls, total: int, start: int, end: int) -> str:
        """Format regions list header."""
        if total == 0:
            return (
                "<b>🌍 Regions</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                "No regions found."
            )
        return (
            f"<b>🌍 Regions ({start + 1}-{end} of {total})</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "Select a region to view details:"
        )

    @classmethod
    def get_region_button_text(cls, region: VPNRegion) -> str:
        """Get button text for a region in the list."""
        icon = cls._GREEN if region.is_available else cls._RED
        flag = cls._get_flag(region.country_code)
        server_count = len(region.servers)
        premium = "💎" if region.is_premium else ""

        return f"{icon} {flag} {region.country_code} | {server_count} srv{' ' + premium if premium else ''}"

    @classmethod
    def format_region_details(
        cls,
        region: VPNRegion,
        servers_count: int = 0,
        total_uplink: int = 0,
        total_downlink: int = 0
    ) -> str:
        """Format detailed region view."""
        flag = cls._get_flag(region.country_code)
        status_icon = cls._GREEN if region.is_available else cls._RED
        status = "Enabled" if region.is_available else "Disabled"

        lines = [
            f"<b>🌍 Region Details</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"<code>{region.id}</code>",
            "",
            f"{flag} <b>Country:</b> {region.country_code}",
            f"💎 <b>Premium:</b> {'Yes' if region.is_premium else 'No'}",
            f"{status_icon} <b>Status:</b> {status}",
            f"🖥 <b>Servers:</b> {servers_count} assigned",
        ]

        # Traffic section
        if total_uplink > 0 or total_downlink > 0:
            total = convert_size_readable(total_uplink + total_downlink)
            up = convert_size_readable(total_uplink)
            down = convert_size_readable(total_downlink)
            lines.extend([
                "",
                f"<b>📊 Traffic (24h):</b>",
                f"  Total: {total}",
                f"  ⬆ {up} | ⬇ {down}",
            ])

        return "\n".join(lines)

    @classmethod
    def format_region_servers_page(
        cls,
        servers: list[VPNServer],
        region_id: UUID,
        page: int,
        health_map: Optional[dict[UUID, ServerStatus]] = None
    ) -> tuple[str, int]:
        """
        Format servers in region page with pagination.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        health_map = health_map or {}
        total = len(servers)
        total_pages = max(1, (total + SERVERS_PER_PAGE - 1) // SERVERS_PER_PAGE)
        start = page * SERVERS_PER_PAGE
        end = min(start + SERVERS_PER_PAGE, total)

        lines = [
            f"<b>🖥 Servers in Region ({start + 1}-{end} of {total})</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            ""
        ]

        if not servers:
            lines.append("No servers in this region.")
        else:
            for srv in servers[start:end]:
                health = health_map.get(srv.uuid)
                if not srv.is_available:
                    icon = cls._RED
                elif health and not health.healthy:
                    icon = "🟡"
                else:
                    icon = cls._GREEN

                domain = getattr(srv.server, 'domain_name', None) or str(srv.uuid)[:8]
                domain = escape(domain)
                latency = f"{health.latency}ms" if health and health.latency else "—"

                lines.append(f"{icon} <b>{domain}</b>")
                lines.append(f"   <code>{srv.uuid}</code>")
                lines.append(f"   Latency: {latency}")
                lines.append("")

        return "\n".join(lines), total_pages

    @classmethod
    def format_available_servers_page(
        cls,
        servers: list[VPNServer],
        region_id: UUID,
        page: int
    ) -> tuple[str, int]:
        """
        Format available servers to add to region.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        total = len(servers)
        total_pages = max(1, (total + SERVERS_PER_PAGE - 1) // SERVERS_PER_PAGE)
        start = page * SERVERS_PER_PAGE
        end = min(start + SERVERS_PER_PAGE, total)

        lines = [
            f"<b>➕ Add Server to Region ({start + 1}-{end} of {total})</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            ""
        ]

        if not servers:
            lines.append("No available servers to add.")
        else:
            lines.append("Select a server to add:")
            lines.append("")
            for srv in servers[start:end]:
                domain = getattr(srv.server, 'domain_name', None) or str(srv.uuid)[:8]
                domain = escape(domain)
                country = srv.country_code or "—"

                lines.append(f"<b>{domain}</b> | {country}")
                lines.append(f"   <code>{srv.uuid}</code>")
                lines.append("")

        return "\n".join(lines), total_pages

    @classmethod
    def format_region_top_users_page(
        cls,
        users: list[UserTrafficStats],
        region: VPNRegion,
        page: int,
        period_label: str = "24h"
    ) -> tuple[str, int]:
        """
        Format top users page for a region with pagination.

        Returns:
            tuple: (formatted_text, total_pages)
        """
        total = len(users)
        total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)
        start = page * USERS_PER_PAGE
        end = min(start + USERS_PER_PAGE, total)

        flag = cls._get_flag(region.country_code)

        lines = [
            f"<b>👥 Top Users - {flag} {region.country_code} ({period_label})</b>",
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
    def format_region_traffic(
        cls,
        region: VPNRegion,
        total_uplink: int,
        total_downlink: int,
        period_label: str = "24h"
    ) -> str:
        """Format region traffic summary."""
        flag = cls._get_flag(region.country_code)
        total = convert_size_readable(total_uplink + total_downlink)
        up = convert_size_readable(total_uplink)
        down = convert_size_readable(total_downlink)

        return (
            f"<b>📊 Traffic - {flag} {region.country_code} ({period_label})</b>\n"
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
    def format_reports_menu(cls, region: VPNRegion) -> str:
        """Format region reports menu text."""
        flag = cls._get_flag(region.country_code)
        return (
            f"<b>📊 Reports - {flag} {region.country_code}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<code>{region.id}</code>\n\n"
            "Select a time period:"
        )
