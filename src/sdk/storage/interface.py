import json
from redis.asyncio import Redis
from motor.motor_asyncio import AsyncIOMotorClient
from multiprocessing import current_process
from typing import Union
from .pool_manager import ConnectionPoolManager


def get_db_gateway(
        **kwargs,
) -> Union[AsyncIOMotorClient, Redis]:
    """
        {
            'dbms': 'mongodb',
            'host': '127.0.0.1',
            'port': 27020,
            'db': 'orders',
            'user': '',
            'password': '',
            'auth_source': 'orders',
        },
        {
            'dbms': 'redis',
            'host': '127.0.0.1',
            'port': REDIS_LOCAL_PORT,
            'db': 0
        }

    :return: Database
    :raises: GateWayOperationError
    """
    manager = ConnectionPoolManager(process_name=current_process().name)
    key = hash(json.dumps(kwargs, sort_keys=True))
    return manager.resolve_connection(
        conn_string=kwargs,
        label=str(key)
    )
