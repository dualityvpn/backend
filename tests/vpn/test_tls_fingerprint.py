"""Only /v4/vpn/config gives its configurations a fingerprint."""
import inspect

from application.web.endpoints import vpn


def test_only_v4_sets_one():
    assert [route.path for route in vpn.router_v4.routes] == ["/v4/vpn/config"]
    assert "tls_fingerprint=V4_TLS_FINGERPRINT" in inspect.getsource(vpn.config_v4)
    for endpoint in (vpn.config_v2, vpn.config_v3):
        assert "tls_fingerprint" not in inspect.getsource(endpoint)
