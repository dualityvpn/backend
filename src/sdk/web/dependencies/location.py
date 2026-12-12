from fastapi import Request

from sdk.geolocation import get_geolocation_service, LocationInfo


def client_ip(request: Request) -> str | None:
    """
    The client's address. Behind this deployment's nginx (config/nginx.conf: the
    realip module resolves the client, then ``X-Real-IP $remote_addr``) only
    ``X-Real-IP`` is trusted; ``X-Forwarded-For`` is appended to, so its first
    value is whatever the client sent. Without the header: the peer address.
    """
    real_ip = request.headers.get("X-Real-IP")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    return request.client.host if request.client else None


def get_location_info(request: Request) -> LocationInfo:
    """
    FastAPI dependency to extract location information from request.

    Returns:
        LocationInfo with country_code, isp, and is_mobile_isp
    """
    return get_geolocation_service().get_location_info(client_ip(request) or "unknown")
