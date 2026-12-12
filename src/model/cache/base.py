from redis import Redis
from pydantic import BaseModel


class BaseCache(BaseModel):

    @classmethod
    def get_storage(cls) -> Redis:
        from sdk.storage import get_db_gateway
        from settings import Settings
        redis = get_db_gateway(**Settings.REDIS_DATABASE)
        return redis
