"""
The uTLS fingerprint in the configuration of /v4/vpn/config (the v3 builder).

Asserts that:
- without a fingerprint the configuration is byte-for-byte the one served before the setting existed
  (fixtures/config_v3.json, written by tests/vpn/config_scenarios.py before the change);
- with one, every TLS outbound carries it: direct, bridge and carried through a bridge (the client
  makes each of their TLS handshakes), in the main region and in geo-routing regions; nothing else changes.
"""
import copy
import json
from pathlib import Path

import pytest

from sdk.xtls.models import TlsFingerprint

from .config_scenarios import render

SNAPSHOT = Path(__file__).parent / "fixtures" / "config_v3.json"


def tls_outbounds(config: dict) -> list[dict]:
    return [o for o in config["outbounds"] if o.get("streamSettings", {}).get("security") == "tls"]


def without_fingerprints(config: dict) -> dict:
    stripped = copy.deepcopy(config)
    for outbound in tls_outbounds(stripped):
        outbound["streamSettings"]["tlsSettings"].pop("fingerprint")
    return stripped


class TestOff:

    def test_the_configuration_is_unchanged(self):
        expected = SNAPSHOT.read_text()
        assert json.dumps(render(), indent=2) + "\n" == expected

    def test_none_is_off(self):
        assert render(tls_fingerprint=None) == json.loads(SNAPSHOT.read_text())


@pytest.mark.parametrize("fingerprint", list(TlsFingerprint))
class TestOn:

    def test_every_tls_outbound_carries_it(self, fingerprint):
        for name, config in render(tls_fingerprint=fingerprint).items():
            outbounds = tls_outbounds(config)
            assert outbounds, name
            for outbound in outbounds:
                assert outbound["streamSettings"]["tlsSettings"]["fingerprint"] == fingerprint.value, outbound["tag"]

    def test_direct_bridge_and_through_a_bridge_in_every_region(self, fingerprint):
        tags = [o["tag"] for config in render(tls_fingerprint=fingerprint).values() for o in tls_outbounds(config)]
        for prefix in ("straight_de_", "straight_nl_", "bridge_de_", "bridge_nl_", "proxied_de_", "proxied_nl_"):
            assert any(tag.startswith(prefix) for tag in tags), prefix

    def test_nothing_else_changes(self, fingerprint):
        assert {name: without_fingerprints(config)
                for name, config in render(tls_fingerprint=fingerprint).items()} == json.loads(SNAPSHOT.read_text())
