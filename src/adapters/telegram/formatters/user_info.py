from uuid import UUID


class UserInfoFormatter:
    """Formatters for user information display."""
    
    @staticmethod
    def format_user_stats(uid: UUID, info: str) -> str:
        """Format user statistics display."""
        return f"📊 Stats for\n{uid}:\n{info}"
    
    @staticmethod
    def format_user_actions_title(uid: UUID) -> str:
        """Format title for user actions menu."""
        return f"Available actions for user <code>{uid}</code>\n"