"""A Mongo database in memory: collections by name, the query and update operators the code uses."""
import asyncio
import copy
import itertools
import operator
import re
from typing import Any, Callable

from pymongo.errors import DuplicateKeyError

# Comparison operators, in a field condition ({"n": {"$lt": 2}}) and in an $expr ({"$lt": ["$a", "$b"]}).
COMPARISONS: dict[str, Callable[[Any, Any], bool]] = {
    "$eq": operator.eq,
    "$ne": operator.ne,
    "$lt": operator.lt,
    "$lte": operator.le,
    "$gt": operator.gt,
    "$gte": operator.ge,
}


def expression_value(doc: dict, operand: Any) -> Any:
    """An $expr operand: "$field" is the document's field, anything else a literal."""
    if isinstance(operand, str) and operand.startswith("$"):
        return doc.get(operand[1:])
    return operand


def matches_expression(doc: dict, expression: dict) -> bool:
    (name, (left, right)), = expression.items()
    return COMPARISONS[name](expression_value(doc, left), expression_value(doc, right))


def matches_condition(value: Any, condition: Any) -> bool:
    if isinstance(condition, dict) and condition and all(key.startswith("$") for key in condition):
        for name, expected in condition.items():
            if name == "$regex":
                flags = re.IGNORECASE if "i" in condition.get("$options", "") else 0
                if not isinstance(value, str) or re.search(expected, value, flags) is None:
                    return False
            if name == "$in" and not (any(item in expected for item in value) if isinstance(value, list)
                                      else value in expected):
                # An array field matches when one of its elements is in the list.
                return False
            if name in COMPARISONS and not any(item is not None and COMPARISONS[name](item, expected)
                                               for item in (value if isinstance(value, list) else [value])):
                # An array field matches when one of its elements does.
                return False
        return True
    return value == condition


def matches(doc: dict, query: dict) -> bool:
    for key, condition in query.items():
        if key == "$and" and not all(matches(doc, part) for part in condition):
            return False
        if key == "$or" and not any(matches(doc, part) for part in condition):
            return False
        if key == "$expr" and not matches_expression(doc, condition):
            return False
        if not key.startswith("$") and not matches_condition(doc.get(key), condition):
            return False
    return True


def apply_update(doc: dict, update: dict) -> None:
    for field, value in update.get("$set", {}).items():
        doc[field] = value
    for field, value in update.get("$inc", {}).items():
        doc[field] = doc.get(field, 0) + value


class FakeCursor:
    def __init__(self, docs: list[dict]):
        self.docs = docs

    def limit(self, count: int) -> "FakeCursor":
        return FakeCursor(self.docs[:count] if count else self.docs)

    def skip(self, count: int) -> "FakeCursor":
        return FakeCursor(self.docs[count:])

    def __aiter__(self):
        self.position = 0
        return self

    async def __anext__(self) -> dict:
        if self.position >= len(self.docs):
            raise StopAsyncIteration
        self.position += 1
        return copy.deepcopy(self.docs[self.position - 1])


class FakeCollection:
    """A Mongo collection. Each call runs without an await inside: it is atomic like one Mongo write."""

    def __init__(self):
        self.docs = []

    async def find_one(self, query: dict, sort=None):
        found = next((doc for doc in self.docs if matches(doc, query)), None)
        return copy.deepcopy(found)

    def find(self, query: dict, sort=None) -> FakeCursor:
        return FakeCursor([doc for doc in self.docs if matches(doc, query)])

    async def count_documents(self, query: dict) -> int:
        return sum(1 for doc in self.docs if matches(doc, query))

    async def insert_one(self, doc: dict):
        self.docs.append(copy.deepcopy(doc))

    async def delete_one(self, query: dict):
        found = next((index for index, doc in enumerate(self.docs) if matches(doc, query)), None)
        if found is not None:
            del self.docs[found]

    async def find_one_and_update(self, query: dict, update: dict, return_document=None):
        found = next((doc for doc in self.docs if matches(doc, query)), None)
        if found is None:
            return None
        apply_update(found, update)
        return copy.deepcopy(found)

    async def replace_one(self, query: dict, replacement: dict, upsert: bool = False):
        for index, doc in enumerate(self.docs):
            if matches(doc, query):
                self.docs[index] = copy.deepcopy(replacement)
                return
        if upsert:
            self.docs.append(copy.deepcopy(replacement))

    async def update_one(self, query: dict, update: dict, upsert: bool = False):
        found = next((doc for doc in self.docs if matches(doc, query)), None)
        if found is not None:
            apply_update(found, update)
        elif upsert:
            self.docs.append(copy.deepcopy(update.get("$setOnInsert", {})))
            apply_update(self.docs[-1], update)

    async def update_many(self, query: dict, update: dict):
        for doc in self.docs:
            if matches(doc, query):
                apply_update(doc, update)


class FakeDatabase(dict):
    def __missing__(self, name):
        self[name] = FakeCollection()
        return self[name]


class IndexedFakeCollection(FakeCollection):
    """
    A collection with the unique indexes this service declares (``application.setup.indexes.INDEXES``): an insert
    that would duplicate one raises DuplicateKeyError as MongoDB does. An upsert lets other tasks run between finding
    no match and inserting, so two concurrent upserts race as they can in MongoDB and one loses the unique index.
    """

    def __init__(self, unique: list[tuple[tuple[str, ...], dict]]):
        super().__init__()
        self.unique = unique

    @staticmethod
    def index_keys(doc: dict, fields: tuple[str, ...]) -> set[tuple]:
        """The keys of ``doc`` in an index on ``fields``: one per element of an array field (a multikey index)."""
        values = [doc.get(field) if isinstance(doc.get(field), list) else [doc.get(field)] for field in fields]
        return set(itertools.product(*values))

    def check_unique(self, new: dict) -> None:
        for fields, partial in self.unique:
            if not matches(new, partial):
                continue
            keys = self.index_keys(new, fields)
            if any(matches(doc, partial) and keys & self.index_keys(doc, fields) for doc in self.docs):
                raise DuplicateKeyError(f"E11000 duplicate key error: {fields}", code=11000)

    async def insert_one(self, doc: dict):
        self.check_unique(doc)
        await super().insert_one(doc)

    async def update_one(self, query: dict, update: dict, upsert: bool = False):
        found = next((doc for doc in self.docs if matches(doc, query)), None)
        if found is not None:
            apply_update(found, update)
            return
        if not upsert:
            return
        await asyncio.sleep(0)  # the race window of an upsert that found nothing
        new = copy.deepcopy(update.get("$setOnInsert", {}))
        apply_update(new, update)
        self.check_unique(new)
        self.docs.append(new)


class IndexedFakeDatabase(dict):
    """A FakeDatabase whose collections enforce the unique indexes declared for them."""

    def __missing__(self, name):
        from application.setup.indexes import INDEXES
        unique = [(tuple(field for field, _ in index.keys), index.options.get("partialFilterExpression", {}))
                  for index in INDEXES if index.collection == name and index.options.get("unique")]
        self[name] = IndexedFakeCollection(unique)
        return self[name]
