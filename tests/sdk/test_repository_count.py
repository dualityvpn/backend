"""MongoRepository.count on the PyMongo the service runs."""
import pytest
from pydantic import Field

from sdk.domain import BaseDomain
from sdk.repository.mongo import MongoRepository
from sdk.repository.mongo.query_builder import QueryBuilder
from tests.fakes.mongo import FakeDatabase


class Counter(BaseDomain):
    @classmethod
    def identity(cls) -> str:
        return "counters"

    name: str
    value: int = Field(default=0)


@pytest.mark.asyncio
async def test_count_counts_the_matching_documents():
    """Regression: count called Collection.count, which PyMongo 4 no longer has (FakeCollection has neither)."""
    database = FakeDatabase()
    for name, value in (("a", 1), ("a", 2), ("b", 1)):
        await database[Counter.identity()].insert_one(Counter(name=name, value=value).serialize())
    repository = MongoRepository(gateway=database, instance=Counter)

    assert await repository.count(QueryBuilder({"name": "a"})) == 2
