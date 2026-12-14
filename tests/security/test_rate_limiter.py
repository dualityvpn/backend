"""
Tests for the rate limiter implementation.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import Request

from sdk.security.rate_limiter import (
    RateLimiter,
    RateLimitExceeded,
    auth_rate_limiter,
    refresh_rate_limiter,
    admin_rate_limiter,
    admin_auth_rate_limiter,
)
from tests.redis_server import needs_redis, redis_url  # noqa: F401


class TestRateLimiter:
    """Test cases for the RateLimiter class."""

    @pytest.fixture
    def mock_request(self):
        """Create a mock FastAPI request."""
        request = MagicMock(spec=Request)
        request.client = MagicMock()
        request.client.host = "192.168.1.1"
        request.headers = {}
        return request

    @pytest.fixture
    def mock_redis(self):
        """Create a mock Redis client."""
        redis = AsyncMock()
        return redis

    def test_the_default_key_is_the_peer_address_without_proxy_headers(self, mock_request):
        assert RateLimiter(requests=5, window_seconds=60).key_func(mock_request) == "192.168.1.1"

    def test_the_default_key_is_x_real_ip_and_ignores_a_spoofed_forwarded_for(self, mock_request):
        """nginx appends to X-Forwarded-For; its first value is what the client sent."""
        mock_request.headers = {"X-Forwarded-For": "1.2.3.4, 203.0.113.9", "X-Real-IP": "203.0.113.9"}
        assert RateLimiter(requests=5, window_seconds=60).key_func(mock_request) == "203.0.113.9"

    def test_forwarded_for_alone_is_not_trusted(self, mock_request):
        mock_request.headers = {"X-Forwarded-For": "1.2.3.4"}
        assert RateLimiter(requests=5, window_seconds=60).key_func(mock_request) == "192.168.1.1"

    def test_default_key_func_returns_none_when_no_ip(self):
        request = MagicMock(spec=Request)
        request.client = None
        request.headers = {}
        assert RateLimiter(requests=5, window_seconds=60).key_func(request) is None

    def test_every_limiter_uses_the_same_client_address_rule(self):
        from sdk.security import rate_limiter
        from sdk.web.dependencies.location import client_ip
        limiters = [v for v in vars(rate_limiter).values() if isinstance(v, RateLimiter)]
        assert limiters and all(limiter.key_func is client_ip for limiter in limiters
                                if limiter.prefix != "ratelimit:subscription_token")

    def test_redis_key_generation(self):
        """Test Redis key format."""
        limiter = RateLimiter(requests=5, window_seconds=60, prefix="test")
        key = limiter._get_redis_key("192.168.1.1")
        assert key == "test:192.168.1.1"

    @pytest.mark.asyncio
    async def test_first_request_allowed(self, mock_request, mock_redis):
        """Test that first request in window is allowed."""
        mock_redis.eval.return_value = [1, 60]

        with patch("sdk.security.rate_limiter.cache_storage", return_value=mock_redis), \
             patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", True):
            limiter = RateLimiter(requests=5, window_seconds=60, prefix="test")
            await limiter(mock_request)  # Should not raise

            mock_redis.eval.assert_called_once()

    @pytest.mark.asyncio
    async def test_request_within_limit(self, mock_request, mock_redis):
        """Test that requests within limit are allowed."""
        mock_redis.eval.return_value = [4, 40]  # 3 requests so far, this is the 4th, limit is 5

        with patch("sdk.security.rate_limiter.cache_storage", return_value=mock_redis), \
             patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", True):
            limiter = RateLimiter(requests=5, window_seconds=60, prefix="test")
            await limiter(mock_request)  # Should not raise

            mock_redis.eval.assert_called_once()

    @pytest.mark.asyncio
    async def test_request_exceeds_limit(self, mock_request, mock_redis):
        """Test that requests exceeding limit raise RateLimitExceeded."""
        mock_redis.eval.return_value = [6, 30]  # Already at limit; 30 seconds until reset

        with patch("sdk.security.rate_limiter.cache_storage", return_value=mock_redis), \
             patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", True):
            limiter = RateLimiter(requests=5, window_seconds=60, prefix="test")

            with pytest.raises(RateLimitExceeded) as exc_info:
                await limiter(mock_request)

            assert exc_info.value.status_code == 429
            assert "Retry-After" in exc_info.value.headers
            assert exc_info.value.headers["Retry-After"] == "30"

    @pytest.mark.asyncio
    async def test_custom_key_func(self, mock_request, mock_redis):
        """Test that custom key function is used."""
        mock_redis.eval.return_value = [1, 60]

        def custom_key_func(request):
            return "custom_key"

        with patch("sdk.security.rate_limiter.cache_storage", return_value=mock_redis), \
             patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", True):
            limiter = RateLimiter(
                requests=5,
                window_seconds=60,
                prefix="test",
                key_func=custom_key_func
            )
            await limiter(mock_request)

            # Check that the custom key was used
            call_args = mock_redis.eval.call_args
            assert "test:custom_key" in call_args[0]

    @pytest.mark.asyncio
    async def test_rate_limit_skipped_when_ip_unknown(self):
        """Test that rate limiting is skipped when IP cannot be determined (fail-open)."""
        request = MagicMock(spec=Request)
        request.client = None
        request.headers = {}

        with patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", True):
            limiter = RateLimiter(requests=1, window_seconds=60, prefix="test")
            # Should not raise, and should not touch Redis
            await limiter(request)


class TestPreConfiguredLimiters:
    """Test pre-configured rate limiter instances."""

    def test_auth_limiter_config(self):
        """Test auth rate limiter configuration."""
        assert auth_rate_limiter.prefix == "ratelimit:auth"
        assert auth_rate_limiter.requests > 0
        assert auth_rate_limiter.window_seconds > 0

    def test_refresh_limiter_config(self):
        """Test refresh rate limiter configuration."""
        assert refresh_rate_limiter.prefix == "ratelimit:refresh"
        assert refresh_rate_limiter.requests > 0
        assert refresh_rate_limiter.window_seconds > 0

    def test_admin_limiter_config(self):
        """Test admin rate limiter configuration."""
        assert admin_rate_limiter.prefix == "ratelimit:admin"
        assert admin_rate_limiter.requests > 0
        assert admin_rate_limiter.window_seconds > 0

    def test_admin_auth_limiter_config(self):
        """Test admin auth rate limiter configuration."""
        assert admin_auth_rate_limiter.prefix == "ratelimit:admin_auth"
        assert admin_auth_rate_limiter.requests > 0
        assert admin_auth_rate_limiter.window_seconds > 0

    def test_auth_stricter_than_refresh(self):
        """Auth limiter should be stricter than refresh limiter."""
        # Auth allows fewer requests per window than refresh
        assert auth_rate_limiter.requests <= refresh_rate_limiter.requests

    def test_admin_auth_is_strictest(self):
        """Admin auth limiter should be the strictest."""
        # Admin auth allows fewer requests than other limiters
        assert admin_auth_rate_limiter.requests <= auth_rate_limiter.requests


class TestRateLimitDisabled:
    """Test rate limiting when globally disabled."""

    @pytest.fixture
    def mock_request(self):
        """Create a mock FastAPI request."""
        request = MagicMock(spec=Request)
        request.client = MagicMock()
        request.client.host = "192.168.1.1"
        request.headers = {}
        return request

    @pytest.mark.asyncio
    async def test_rate_limit_bypassed_when_disabled(self, mock_request):
        """Test that rate limiting is bypassed when RATE_LIMIT_ENABLED is False."""
        with patch("sdk.security.rate_limiter.Settings") as mock_settings:
            mock_settings.RATE_LIMIT_ENABLED = False

            limiter = RateLimiter(requests=1, window_seconds=60, prefix="test")
            # Should not raise even though we never set up Redis mock
            await limiter(mock_request)


class TestCounterAgainstRealRedis:
    """The counting script itself, run by a real Redis (skipped where no redis-server binary exists)."""

    @staticmethod
    def client(url):
        from redis.asyncio import Redis
        return Redis.from_url(url)

    @needs_redis
    @pytest.mark.asyncio
    async def test_the_counter_always_has_an_expiry_and_the_limit_holds_under_concurrency(self, redis_url):  # noqa: F811
        import asyncio
        redis = self.client(redis_url)
        limiter = RateLimiter(requests=5, window_seconds=60, prefix="real", always_on=True)
        with patch("sdk.security.rate_limiter.cache_storage", return_value=redis):
            results = await asyncio.gather(*[limiter.hit("client") for _ in range(40)], return_exceptions=True)
        allowed = [r for r in results if r is None]
        refused = [r for r in results if isinstance(r, RateLimitExceeded)]
        assert (len(allowed), len(refused)) == (5, 35)
        assert 0 < await redis.ttl("real:client") <= 60
        assert all(1 <= int(r.headers["Retry-After"]) <= 60 for r in refused)
        await redis.close()

    @needs_redis
    @pytest.mark.asyncio
    async def test_a_counter_left_without_an_expiry_is_given_one(self, redis_url):  # noqa: F811
        """What the old GET/SETEX/INCR sequence could leave behind: a client locked out for ever."""
        redis = self.client(redis_url)
        await redis.set("real:stuck", 999)
        assert await redis.ttl("real:stuck") == -1
        limiter = RateLimiter(requests=5, window_seconds=60, prefix="real", always_on=True)
        with patch("sdk.security.rate_limiter.cache_storage", return_value=redis):
            with pytest.raises(RateLimitExceeded):
                await limiter.hit("stuck")
        assert 0 < await redis.ttl("real:stuck") <= 60, "it now expires, so the client gets back in"
        await redis.close()

    @needs_redis
    @pytest.mark.asyncio
    async def test_the_window_ends(self, redis_url):  # noqa: F811
        import asyncio
        redis = self.client(redis_url)
        limiter = RateLimiter(requests=1, window_seconds=1, prefix="real", always_on=True)
        with patch("sdk.security.rate_limiter.cache_storage", return_value=redis):
            await limiter.hit("w")
            with pytest.raises(RateLimitExceeded):
                await limiter.hit("w")
            await asyncio.sleep(1.2)
            await limiter.hit("w")
        await redis.close()

    @pytest.mark.asyncio
    async def test_an_always_on_limiter_ignores_the_global_switch(self, mock_redis=None):
        redis = AsyncMock()
        redis.eval.return_value = [9, 12]
        request = MagicMock(spec=Request)
        request.client = MagicMock(host="203.0.113.5")
        request.headers = {}
        with patch("sdk.security.rate_limiter.cache_storage", return_value=redis), \
                patch("sdk.security.rate_limiter.Settings.RATE_LIMIT_ENABLED", False):
            await RateLimiter(requests=5, window_seconds=60, prefix="t")(request)   # switched off: not counted
            with pytest.raises(RateLimitExceeded):
                await RateLimiter(requests=5, window_seconds=60, prefix="t", always_on=True)(request)

    @pytest.mark.asyncio
    async def test_fail_open_lets_the_request_through_when_redis_is_down(self):
        redis = AsyncMock()
        redis.eval.side_effect = ConnectionError("down")
        with patch("sdk.security.rate_limiter.cache_storage", return_value=redis):
            await RateLimiter(requests=1, window_seconds=60, prefix="t", fail_open=True).hit("x")
            with pytest.raises(ConnectionError):
                await RateLimiter(requests=1, window_seconds=60, prefix="t").hit("x")
