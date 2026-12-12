from .exceptions import NotCallableNestedUnitCollection
from .query_unit import QueryUnit


class QueryBuilder(QueryUnit):
    """
    Builds a search query.
    Has no child units: it is the leaf of the QueryUnit hierarchy
    """

    def __init__(self, expression: dict):
        super().__init__()
        self.__units__ = None
        self.expression = expression

    def build_query(self) -> dict:
        """
        Build the query from all of its units
        :return: dict
        """
        return self.expression

    def add(self, unit: "QueryUnit") -> int:
        """
        Add a unit to the query
        :param unit: a part of the query
        :return: index
        """
        raise NotCallableNestedUnitCollection

    def remove(self, unit: "QueryUnit") -> None:
        """
        Remove a unit from the query
        :param unit: a part of the query
        :return: None
        """
        raise NotCallableNestedUnitCollection

    def get_child(self, index: int) -> "QueryUnit":
        """
        Get a child unit of the query by its index
        :param index: index of the unit
        :return: BaseQueryUnit
        """
        raise NotCallableNestedUnitCollection

    def is_unit(self) -> bool:
        """Whether the object has units"""
        return bool(self.expression)
