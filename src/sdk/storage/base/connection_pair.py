from typing import NamedTuple, Type
from ..base.base_connection_string import BaseConnectionString
from ..base.base_gateway import BaseGateWay


class ConnectionPair(NamedTuple):

    settings: Type[BaseConnectionString]
    gateway: BaseGateWay
