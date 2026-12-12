from enum import Enum
from typing import Optional
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from ..base.base_gateway import BaseGateWay
from .connection_string import MongoConnectionString


class MongoReadPreference(Enum):
    PRIMARY = 'primary'
    PRIMARY_PREFERRED = 'primaryPreferred'
    SECONDARY = 'secondary'
    SECONDARY_PREFERRED = 'secondaryPreferred'
    NEAREST = 'nearest'


class MongoGateWay(BaseGateWay):
    # Immediately begin connecting to MongoDB in the background.
    # Otherwise connect on the first operation.
    connect: bool = False

    # Utilities for choosing which member of a replica set to read from.
    read_preference: str = MongoReadPreference.PRIMARY.value

    # The maximum allowable number of concurrent connections to each
    # connected server. Requests to a server will block if there are
    # `maxPoolSize` outstanding connections to the requested server.
    # Defaults to 100. Cannot be 0.
    max_pool_size: int = 1024

    # wait_queue_multiple is multiplied by max_pool_size
    # to give the number of threads allowed to wait for a socket at one
    # time. Defaults to ``None`` (no limit)
    wait_queue_multiple: int = 10

    # How long (in milliseconds)
    # a thread will wait for a socket from the pool if the pool has no
    # free sockets. Defaults to ``None`` (no timeout).
    wait_queue_timeout_ms: int = 1000

    # The number of milliseconds between periodic server checks,
    # or None to accept the default frequency of 10 seconds.
    heart_beat_frequency_ms: int = 10 * 1000

    # The name of the application that created this MongoClient instance
    app_name: Optional[str] = None

    # Whether supported write operations executed within this
    # MongoClient will be retried once after a network error
    retry_writes: bool = True

    # Whether supported read operations executed within this
    # MongoClient will be retried once after a network error
    retry_reads: bool = True

    def __init__(self):
        super().__init__()

    def get_gateway(self, connection_string: MongoConnectionString) -> AsyncIOMotorDatabase:
        connection: AsyncIOMotorClient = AsyncIOMotorClient(
            str(connection_string),
            maxPoolSize=self.max_pool_size,
            waitQueueMultiple=self.wait_queue_multiple,
            waitQueueTimeoutMS=self.wait_queue_timeout_ms,
        )
        db: AsyncIOMotorDatabase = connection[connection_string.db]
        return db

    async def health_check(self):
        raise NotImplementedError()
