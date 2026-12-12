from redis.asyncio import Redis, ConnectionPool, SSLConnection
from ..base.base_gateway import BaseGateWay
from .connection_string import RedisConnectionString


class RedisGateWay(BaseGateWay):

    # Decodes byte sting by default
    decode_responses: bool = True

    # Ensure that a health check is run on any connection that has been idle
    # for N or more seconds just before a command is executed on that connection.
    health_check_interval: int = 15

    def __init__(self):
        super().__init__()

    def get_gateway(self, connection_string: RedisConnectionString) -> Redis:
        if connection_string.use_ssl:
            pool: ConnectionPool = ConnectionPool(
                host=connection_string.host,
                port=connection_string.port,
                password=connection_string.password,
                connection_class=SSLConnection,
                ssl_cert_reqs=None if not connection_string.use_ssl else "required",
                ssl_ca_certs=connection_string.absolute_cert_path() if connection_string.is_tls else None,
            )
        else:
            pool: ConnectionPool = ConnectionPool(
                host=connection_string.host,
                port=connection_string.port,
                password=connection_string.password,
            )
        return Redis(connection_pool=pool)

    async def health_check(self):
        raise NotImplementedError()
