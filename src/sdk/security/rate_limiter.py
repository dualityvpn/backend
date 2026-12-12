"""
Rate Limiter for FastAPI endpoints using Redis.

Implements a sliding window rate limiting algorithm with configurable
limits per IP address or custom key.
"""
import hashlib
import logging
from typing import Callable
from fastapi import Request, HTTPException, status
from usecases.storage.shortcuts import cache_storage
from sdk.web.dependencies.location import client_ip
from settings import Settings


logger = logging.getLogger(__name__)


class RateLimitExceeded(HTTPException):
    """Exception raised when rate limit is exceeded."""

    def __init__(self, retry_after: int):
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)}
        )


class RateLimiter:
    """
    Redis-backed rate limiter using sliding window algorithm.

    Usage:
        # Create a limiter: 5 requests per 60 seconds
        auth_limiter = RateLimiter(requests=5, window_seconds=60, prefix="auth")

        @router.post("/login")
        async def login(request: Request, _: None = Depends(auth_limiter)):
            ...
    """

    def __init__(
        self,
        requests: int,
        window_seconds: int,
        prefix: str = "ratelimit",
        key_func: Callable[[Request], str | None] | None = None,
        always_on: bool = False,
        fail_open: bool = False,
    ):
        """
        Initialize rate limiter.

        Args:
            requests: Maximum number of requests allowed in the window
            window_seconds: Time window in seconds
            prefix: Redis key prefix for this limiter
            key_func: Optional function to extract rate limit key from request.
                      Defaults to the client address (``client_ip``).
            always_on: Enforce the limit whatever RATE_LIMIT_ENABLED says (for an
                      endpoint whose protection must not depend on a switch)
            fail_open: Let the request through when Redis cannot be reached,
                      instead of failing it
        """
        self.requests = int(requests)
        self.window_seconds = int(window_seconds)
        self.prefix = prefix
        self.always_on = always_on
        self.fail_open = fail_open
        self.key_func = key_func or client_ip

    def _get_redis_key(self, identifier: str) -> str:
        """Generate Redis key for the rate limit counter."""
        return f"{self.prefix}:{identifier}"

    # One atomic step: count the request, and give the counter its lifetime when
    # it has none. A separate GET / SETEX / INCR can leave a counter without an
    # expiry (two first requests racing, or a crash in between), and a counter
    # that never expires locks its client out forever.
    COUNT_SCRIPT = """
    local count = redis.call('INCR', KEYS[1])
    if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
        redis.call('EXPIRE', KEYS[1], ARGV[1])
    end
    return {count, redis.call('TTL', KEYS[1])}
    """

    async def _check_rate_limit(self, request: Request) -> None:
        """
        Check if request is within rate limits.

        Raises:
            RateLimitExceeded: If rate limit is exceeded
        """
        if not self.always_on and not Settings.RATE_LIMIT_ENABLED:
            return

        identifier = self.key_func(request)
        if identifier is None:
            return  # Fail-open: skip rate limiting if IP unknown
        await self.hit(identifier)

    async def hit(self, identifier: str) -> None:
        """
        Count one request of ``identifier`` against the limit.

        Raises:
            RateLimitExceeded: If this request is over the limit for the window
        """
        redis_key = self._get_redis_key(identifier)
        try:
            count, ttl = await cache_storage().eval(self.COUNT_SCRIPT, 1, redis_key, int(self.window_seconds))
        except Exception:
            if not self.fail_open:
                raise
            # A limiter that cannot count must not take the endpoint down with it.
            logger.warning("rate limiter %s: counter unavailable, request let through", self.prefix)
            return
        if int(count) > self.requests:
            raise RateLimitExceeded(retry_after=max(int(ttl), 1))

    async def __call__(self, request: Request) -> None:
        """FastAPI dependency interface."""
        await self._check_rate_limit(request)


# Pre-configured rate limiters for common use cases

# Auth endpoints: Stricter limits to prevent brute force
# Default: 5 attempts per minute for login/signup/restore
auth_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_AUTH_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_AUTH_WINDOW,
    prefix="ratelimit:auth"
)

# Auth endpoints: Relaxed limit for token refresh
# Default: 20 requests per minute (legitimate apps refresh frequently)
refresh_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_REFRESH_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_REFRESH_WINDOW,
    prefix="ratelimit:refresh"
)

# Admin endpoints: Moderate limits
# Default: 30 requests per minute
admin_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_ADMIN_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_ADMIN_WINDOW,
    prefix="ratelimit:admin"
)

# Admin auth: Stricter to prevent brute force on admin credentials
# Default: 3 attempts per 5 minutes
admin_auth_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_ADMIN_AUTH_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_ADMIN_AUTH_WINDOW,
    prefix="ratelimit:admin_auth"
)


def subscription_token_key(token: str) -> str:
    """The counter key of one subscription: a digest, so the secret is never a Redis key."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]


# The public subscription URL, per client address (slows token guessing); always on, fail-open.
subscription_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_SUBSCRIPTION_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_SUBSCRIPTION_WINDOW,
    prefix="ratelimit:subscription",
    always_on=True,
    fail_open=True,
)

# Per subscription (a client refreshing in a loop), counted only once the token is known to be real.
subscription_token_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_SUBSCRIPTION_TOKEN_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_SUBSCRIPTION_TOKEN_WINDOW,
    prefix="ratelimit:subscription_token",
    always_on=True,
    fail_open=True,
)

# Voucher redemption attempts per account (slows key guessing); always on, and closed when the
# counter cannot be reached (a guess must not get through uncounted).
voucher_redeem_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_VOUCHER_REDEEM_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_VOUCHER_REDEEM_WINDOW,
    prefix="ratelimit:voucher_redeem",
    always_on=True,
)

# Partner cabinet changes per account (signup, wallet, payout request; each wallet change alerts the
# operators); always on, open when the counter cannot be reached (nothing is guessed through it).
partner_change_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_PARTNER_CHANGE_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_PARTNER_CHANGE_WINDOW,
    prefix="ratelimit:partner_change",
    always_on=True,
    fail_open=True,
)

# The public lookups of a partner's follower page (the display name of a code), per client address; always on,
# open when the counter cannot be reached (it reveals nothing but a name the partner chose to show).
partner_public_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_PARTNER_PUBLIC_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_PARTNER_PUBLIC_WINDOW,
    prefix="ratelimit:partner_public",
    always_on=True,
    fail_open=True,
)

# Clicks of a partner's link page reported, per client address (the site reports them from its server, so this is
# mostly the site's whole traffic); always on, open when the counter cannot be reached.
partner_click_rate_limiter = RateLimiter(
    requests=Settings.RATE_LIMIT_PARTNER_CLICK_REQUESTS,
    window_seconds=Settings.RATE_LIMIT_PARTNER_CLICK_WINDOW,
    prefix="ratelimit:partner_click",
    always_on=True,
    fail_open=True,
)

# The clicks one link page can gain in a window (keyed by model.partner.link_counter_key): what bounds an inflated
# count. Over it a click is answered like any other and not counted.
partner_link_click_cap = RateLimiter(
    requests=Settings.RATE_LIMIT_PARTNER_LINK_CLICKS,
    window_seconds=Settings.RATE_LIMIT_PARTNER_LINK_CLICKS_WINDOW,
    prefix="ratelimit:partner_link_click",
    always_on=True,
    fail_open=True,
)
