import logging
import time
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


logger = logging.getLogger("uvicorn.access")

# Path prefixes to exclude from access logging (high-frequency endpoints)
# Add more prefixes as needed
SKIP_ACCESS_LOG_PREFIXES = (
    "/v1/auth/refresh",
    "/v1/client/version",
    "/v1/client/features",
    "/v1/profile",
    "/v1/client/connection/touch",  # example
    "/v2/vpn/availability",
    "/v2/vpn/availableRoutes",
    "/health",  # example
)


# Paths whose last segment is a secret (a bearer token in the URL): the access
# log gets the prefix only.
SECRET_PATH_PREFIXES = (
    "/v1/sub/",
    "/email/confirm/",
    "/password/confirm/",
)


def loggable_path(path: str) -> str:
    """The request path as it may be written to the access log."""
    for prefix in SECRET_PATH_PREFIXES:
        if path.startswith(prefix):
            return f"{prefix}***"
    return path


class AccessLogMiddleware(BaseHTTPMiddleware):
    """
    Middleware that logs HTTP access: method, path, status and duration.
    The client address is not written to the log.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        start_time = time.time()

        response = await call_next(request)

        # Skip logging for high-frequency endpoints
        if not request.url.path.startswith(SKIP_ACCESS_LOG_PREFIXES):
            process_time = time.time() - start_time

            logger.info(
                '"%s %s HTTP/%s" %d %.2fms',
                request.method,
                loggable_path(request.url.path),
                request.scope.get("http_version", "1.1"),
                response.status_code,
                process_time * 1000,
            )

        return response
