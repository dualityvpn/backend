
class UnitError(Exception):
    """Base exception of the query_unit module"""


class NotCallableNestedUnitCollection(Exception):
    """
    Raised when the nested collection __units__
    of a child object cannot be used
    """
