import ujson
from typing import TypeVar
from pydantic import BaseModel


class BaseHashComparable(object):
    @property
    def hash(self) -> str:
        raise NotImplementedError

    def __eq__(self, other: "BaseHashComparable"):
        return self.hash == other.hash


class BaseDomain(BaseModel):

    def serialize(self) -> dict:
        # FIXME pydantic 2.0
        return ujson.loads(self.json())

    @classmethod
    def identity(cls) -> str:
        raise NotImplementedError("Model must have its identity")


BaseDomainTV = TypeVar('BaseDomainTV', bound=BaseDomain)    # Base Domain TypeVAR
