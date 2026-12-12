from uuid import UUID

from pydantic import BaseModel

from model.vpn.usage import NetworkUsage, TrafficData


def account_id(client_name: str) -> UUID | None:
    """The account a node's client belongs to, or None when the client is not an account's."""
    try:
        return UUID(client_name)
    except ValueError:
        return None


class NodeTrafficReport(BaseModel):
    """A node's answer to a stats request, as the node sends it: one counter per client name.

    The backend names its clients by account id. A node can hold a client with any other name
    (one added by hand for a test, for instance), so the names are plain strings here and the
    accounts are picked out in ``account_usage``.
    """

    inbound: TrafficData
    users: dict[str, TrafficData]

    def account_usage(self) -> NetworkUsage:
        """The traffic of the accounts; a client that is not an account's is left out."""
        accounts: dict[UUID, TrafficData] = {
            account: counters
            for name, counters in self.users.items()
            if (account := account_id(name)) is not None
        }
        return NetworkUsage(inbound=self.inbound, users=accounts)
