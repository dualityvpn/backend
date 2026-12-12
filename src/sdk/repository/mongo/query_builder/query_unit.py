import typing

from .base_query_unit import BaseQueryUnit


class QueryUnit(BaseQueryUnit):
    def __init__(self):
        self.__units__: typing.List["QueryUnit"] = list()

    def add(self, unit: typing.Union[None, "QueryUnit"]) -> "QueryUnit":
        """
        Add a unit to the query.
        Returns itself with the unit added, so that additions can be chained. For example:
        my_object = QueryUnit().add(...).add(...).add(...)
        :param unit: a part of the query
        :return: QueryUnit
        """
        if unit and unit.is_unit():
            self.__units__.append(unit)
        return self

    def remove(self, unit: "QueryUnit") -> None:
        """
        Remove a unit from the query
        :param unit: a part of the query
        :return: None
        """
        self.__units__.remove(unit)

    def get_child(self, index: int) -> "QueryUnit":
        """
        Get a child unit of the query by its index
        :param index: index of the unit
        :return: BaseQueryUnit
        """
        return self.__units__[index]

    def build_query(self) -> dict:
        """
        Build the query from all of its units
        :return: dict
        """
        query = {}
        for unit in filter(lambda x: x and x.is_unit(), self.__units__):
            query.update(unit.build_query())
        return query

    def is_unit(self) -> bool:
        """Whether the object has units"""
        return bool(self.__units__)
