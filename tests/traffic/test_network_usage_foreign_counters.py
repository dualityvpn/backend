"""A node's traffic report holds one counter per client; only the accounts' are the backend's."""
from uuid import uuid4

import pytest
from pydantic import ValidationError


from adapters.vpn_server.node_report import NodeTrafficReport, account_id
from model.vpn.usage import NetworkUsage


def report(users: dict) -> dict:
    return {"inbound": {"uplink": 10, "downlink": 20}, "users": users}


def test_a_client_that_is_not_an_accounts_does_not_cost_the_accounts_their_traffic():
    account = uuid4()
    usage = NodeTrafficReport.model_validate(report({
        str(account): {"uplink": 1, "downlink": 2},
        f"probe-{uuid4()}": {"uplink": 5, "downlink": 5},
    })).account_usage()

    assert list(usage.users) == [account]
    assert usage.users[account].total == 3
    assert usage.inbound.total == 30


def test_a_report_of_accounts_only_is_kept_whole():
    first, second = uuid4(), uuid4()
    usage = NodeTrafficReport.model_validate(report({
        str(first): {"uplink": 1, "downlink": 1},
        str(second): {"uplink": 2, "downlink": 2},
    })).account_usage()

    assert set(usage.users) == {first, second}


def test_a_node_with_no_clients_reports_no_accounts():
    assert NodeTrafficReport.model_validate(report({})).account_usage().users == {}


@pytest.mark.parametrize("name", ["probe-1", "", "not-a-uuid"])
def test_a_name_that_is_not_an_account_id_belongs_to_no_account(name):
    assert account_id(name) is None


def test_the_accounts_usage_itself_stays_strict():
    with pytest.raises(ValidationError):
        NetworkUsage.model_validate(report({"probe-1": {"uplink": 1, "downlink": 1}}))
