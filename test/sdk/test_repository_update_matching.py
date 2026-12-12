"""MongoRepository.update_matching: one conditional atomic write that returns the updated document."""
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import Field
from pymongo import ReturnDocument

from sdk.domain import BaseDomain
from sdk.repository.mongo import MongoRepository
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder


class Counter(BaseDomain):
    @classmethod
    def identity(cls) -> str:
        return "counters"

    name: str
    value: int = Field(default=0)


def repository_returning(document: dict | None) -> tuple[MongoRepository, AsyncMock]:
    collection = MagicMock()
    collection.find_one_and_update = AsyncMock(return_value=document)
    gateway = MagicMock()
    gateway.__getitem__.return_value = collection
    return MongoRepository(gateway=gateway, instance=Counter), collection.find_one_and_update


@pytest.mark.asyncio
async def test_returns_the_updated_document_and_writes_the_filter_and_operator_in_one_call():
    repository, find_one_and_update = repository_returning({"name": "a", "value": 2})
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"name": "a"}))
    spec.add(QueryBuilder({"value": {"$lt": 2}}))

    updated = await repository.update_matching(spec=spec, custom_update_set={"$inc": {"value": 1}})

    assert updated == Counter(name="a", value=2)
    find_one_and_update.assert_awaited_once_with(
        {"$and": [{"name": "a"}, {"value": {"$lt": 2}}]},
        {"$inc": {"value": 1}},
        return_document=ReturnDocument.AFTER,
    )


@pytest.mark.asyncio
async def test_returns_none_when_no_document_matches():
    repository, _ = repository_returning(None)

    updated = await repository.update_matching(
        spec=QueryBuilder({"name": str(uuid4())}), custom_update_set={"$inc": {"value": 1}}
    )

    assert updated is None
