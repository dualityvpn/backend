from typing import Dict

from pymongo.database import Database
from redis.asyncio import Redis
from typing import Union

from .base.connection_pool import ConnectionPoolMeta
from .base.base_connection_string import BaseConnectionString
from .base.base_gateway import BaseGateWay, GateWayOperationError
from .base.connection_pair import ConnectionPair

from .pool import ConnectionPool


class ConnectionPoolManager(metaclass=ConnectionPoolMeta):
    """
    DATABASE = {
        'default': {
            'dbms': 'mongodb',
            'host': '127.0.0.1',
            'port': 27020,
            'db': 'orders',
            'user': '',
            'password': '',
            'auth_source': 'orders',
        },
        'redis-redis': {
            'dbms': 'redis',
            'host': '127.0.0.1',
            'port': REDIS_LOCAL_PORT,
            'db': 2
        }
    }
    """
    def __init__(self, process_name: str):
        self.process_name: str = process_name
        self.__pool_handler: ConnectionPool = ConnectionPool()

    def resolve_connection(
            self,
            conn_string: Dict,
            label: str
    ) -> Union[Database, Redis]:
        connection: ConnectionPair = self.__pool_handler.resolve_gateway(
            dbm=conn_string.get('dbms')
        )
        gateway: BaseGateWay = connection.gateway
        try:
            res = gateway.get_from_pool(label=label)
            return res
        except GateWayOperationError:
            # Create a connection and add it to the pool
            connection_string: BaseConnectionString = connection.settings(**conn_string)
            gateway.add_to_pool(
                label=label,
                connection=gateway.get_gateway(
                    connection_string=connection_string
                )
            )
        res = gateway.get_from_pool(label=label)
        return res
