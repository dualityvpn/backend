from typing import Union
from sdk.lock import Lock
from sdk.storage import get_db_gateway
from settings import Settings


class DMELock:
    """
    Distributed Mutual Exclusion Lock
    """

    @classmethod
    def create_lock(
            cls,
            resource: str,
            timeout: int = 10,
            blocking: bool = True,
            blocking_timeout: Union[int, float] = 5
    ) -> Lock:
        return Lock(
            redis=get_db_gateway(**Settings.REDIS_DATABASE),
            name=resource,
            timeout=timeout,
            blocking=blocking,
            blocking_timeout=blocking_timeout
        )
