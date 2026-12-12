from abc import ABC, abstractmethod
from typing import Any, Dict
from .base_connection_string import BaseConnectionString


class GateWayOperationError(Exception):
    pass


class BaseGateWay(ABC):

    def __init__(self):
        self.__CONNECTION_POOL__: Dict[str, Any] = dict()

    @abstractmethod
    def get_gateway(self, connection_string: BaseConnectionString) -> Any:
        raise NotImplementedError()

    @abstractmethod
    async def health_check(self):
        raise NotImplementedError()

    def add_to_pool(self, label: str, connection: Any):
        if label not in self.__CONNECTION_POOL__:
            self.__CONNECTION_POOL__[label] = connection

    def get_from_pool(self, label: str):
        try:
            return self.__CONNECTION_POOL__[label]
        except KeyError:
            raise GateWayOperationError(f"Unable to get {label} from pool. Connection does not exist.")

    def remove_from_pool(self, label: str):
        try:
            del self.__CONNECTION_POOL__[label]
        except KeyError:
            # No matching connection: nothing to do, it is taken as already removed
            pass
