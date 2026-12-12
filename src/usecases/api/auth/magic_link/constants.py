"""Constants for magic link authentication."""


class MagicLinkConstants:
    """Constants used in magic link authentication flow."""

    # Redis key prefix for magic link tokens
    REDIS_KEY_PREFIX = "magic_link"

    # Token expiration time in seconds (5 minutes)
    TOKEN_EXPIRATION_SECONDS = 300

    # Token length for URL-safe generation
    TOKEN_LENGTH = 32

    # Default fingerprint for mobile-to-web authentication
    DEFAULT_FINGERPRINT = "mobile_to_web"

    @classmethod
    def get_redis_key(cls, token: str) -> str:
        """
        Generate Redis key for a magic link token.

        Args:
            token: The magic link token

        Returns:
            Redis key string
        """
        return f"{cls.REDIS_KEY_PREFIX}:{token}"
