"""The bridged countries come from settings, not from code."""
from unittest.mock import patch

import pytest

from settings import Settings
from usecases.api.vpn.bridging import is_bridged_country


class TestBridgedCountry:

    def test_nothing_is_bridged_by_default(self):
        with patch.object(Settings, "VPN_BRIDGE_COUNTRIES", []):
            assert not is_bridged_country("AQ")

    @pytest.mark.parametrize("country", ["AQ", "aq"])
    def test_a_configured_country_is_bridged_in_any_case(self, country):
        with patch.object(Settings, "VPN_BRIDGE_COUNTRIES", ["Aq"]):
            assert is_bridged_country(country)

    @pytest.mark.parametrize("country", ["DE", "", None])
    def test_other_or_unknown_countries_are_not(self, country):
        with patch.object(Settings, "VPN_BRIDGE_COUNTRIES", ["AQ"]):
            assert not is_bridged_country(country)

