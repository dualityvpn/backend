from abc import ABCMeta
from abc import abstractmethod


class BaseQueryUnit(metaclass=ABCMeta):
    """
    Abstract class of a MongoDB query, or of a part of one.
    Pattern: Composite
    """

    @abstractmethod
    def add(self, unit: "BaseQueryUnit") -> "BaseQueryUnit":
        """
        Add a unit to the query
        Returns itself with the unit added, so that additions can be chained.
        :param unit: a part of the query
        :return: BaseQueryUnit
        """
        raise NotImplementedError

    @abstractmethod
    def remove(self, unit: "BaseQueryUnit") -> None:
        """
        Remove a unit from the query
        :param unit: a part of the query
        :return: None
        """
        raise NotImplementedError

    @abstractmethod
    def get_child(self, index: int) -> "BaseQueryUnit":
        """
        Get a child unit of the query by its index
        :param index: index of the unit
        :return: BaseQueryUnit
        """
        raise NotImplementedError

    @abstractmethod
    def build_query(self) -> dict:
        """
        Build the query from all of its units
        :return: dict
        """
        raise NotImplementedError

    @abstractmethod
    def is_unit(self) -> bool:
        """Whether the object has units"""
        raise NotImplementedError
