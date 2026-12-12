from html import escape
from uuid import UUID
from model.repr.data import convert_size_readable
from model.vpn.status import ServerStatus


class ServerStatusFormatter:
    """Formatters for server status information."""
    
    _GREEN = "🟢"
    _RED = "🔴"
    
    @classmethod
    def format_server_statuses(cls, statuses: list[ServerStatus], cached_usage: dict[UUID, dict]) -> list[str]:
        """Format multiple server statuses for display."""
        statuses_sorted = sorted(
            statuses,
            key=lambda s: (s.latency is None, s.latency if s.latency is not None else 0)
        )

        lines: list[str] = ["<b>📊 Server Status</b>"]

        for srv in statuses_sorted:
            icon = cls._GREEN if srv.healthy else cls._RED
            latency = f"{srv.latency}\u202Fms" if srv.latency is not None else "—"
            uplink: int | str = "Unknown"
            downlink: int | str = "Unknown"
            if srv.server_id in cached_usage:
                usage = cached_usage[srv.server_id]
                inbound = usage["usage"]["inbound"]
                uplink = convert_size_readable(inbound["uplink"])
                downlink = convert_size_readable(inbound["downlink"])
            # Escape values to prevent HTML parsing errors
            config_id = escape(str(srv.config_id or "—"))
            host = escape(str(srv.host or "—"))
            lines.append(
                f"{icon} <code>{config_id}</code> • "
                f"<code>{srv.server_id}</code>\n"
                f" └ 🤖<b>{host}</b>\n"
                f" └ ⬆<b>{uplink}/{downlink}⬇</b>\n"
                f" └ 🏓latency: <b>{latency}</b>"
            )

        # Split into multiple messages if needed (Telegram limit: 4096 chars)
        messages: list[str] = []
        current_lines: list[str] = [lines[0]]  # Start with header
        current_len = len(lines[0])

        for line in lines[1:]:
            line_len = len(line) + 1  # +1 for newline
            if current_len + line_len > 4000:  # Leave margin for safety
                messages.append("\n".join(current_lines))
                current_lines = [f"<b>📊 Server Status (continued)</b>"]
                current_len = len(current_lines[0])
            current_lines.append(line)
            current_len += line_len

        if current_lines:
            messages.append("\n".join(current_lines))

        return messages
    
    @classmethod
    def format_single_server_status(
        cls, 
        server_status: ServerStatus, 
        cached_usage: dict[UUID, dict], 
        server_domain: str = None,
        country_code: str = None,
        is_available: bool = None
    ) -> str:
        """Format a single server's detailed status information."""
        icon = cls._GREEN if server_status.healthy else cls._RED
        availability_icon = cls._GREEN if is_available else cls._RED
        latency = f"{server_status.latency}\u202Fms" if server_status.latency is not None else "—"
        
        uplink: str = "Unknown"
        downlink: str = "Unknown"
        if server_status.server_id in cached_usage:
            usage = cached_usage[server_status.server_id]
            inbound = usage["usage"]["inbound"]
            uplink = convert_size_readable(inbound["uplink"])
            downlink = convert_size_readable(inbound["downlink"])
        
        server_id_short = str(server_status.server_id)[:8]
        lines = [
            f"{icon} <b>Server {server_id_short}</b>",
            f"🌐 <b>Domain:</b> <code>{server_domain or server_status.host}</code>",
        ]
        
        if country_code:
            lines.append(f"📍 <b>Region:</b> {country_code}")
        
        if is_available is not None:
            status_text = "Enabled" if is_available else "Disabled"
            lines.append(f"{availability_icon} <b>Status:</b> {status_text}")
        
        lines.extend([
            f"🏓 <b>Latency:</b> {latency}",
            f"📊 <b>Traffic:</b> ⬆{uplink}/{downlink}⬇",
            f"🤖 <b>Host:</b> <code>{server_status.host}</code>"
        ])
        
        return "\n".join(lines)