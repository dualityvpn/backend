from typing import List, Type, Dict, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ReturnDocument

from .query_builder.aggregate_query_unit import AggregateQueryUnit
from .query_builder.query_unit import QueryUnit
from ...domain.base import BaseDomain
from ...usecase.exception import ApplicationError

class MongoRepository:

    def __init__(
        self,
        gateway: AsyncIOMotorDatabase = None,
        instance: Type[BaseDomain] = None,
    ):
        self.gateway = gateway
        self.instance: Type[BaseDomain] = instance
        self.domain_identity = instance.identity()

    async def create(self, item: BaseDomain):
        await self.gateway[self.domain_identity].insert_one(item.serialize())

    async def delete(self, spec: QueryUnit):
        query = self.__build_query__(spec)
        if query == {}:
            raise ApplicationError(message="[REPO]  Specification is too broad to delete")
        await self.gateway[self.domain_identity].delete_one(query)

    async def update(
            self,
            item: BaseDomain,
            spec: QueryUnit,
            upsert: bool = True,
            custom_update_set: Optional[Dict] = None
    ):
        # A whole-document replace unless an update operator with content is given
        # ("$set", "$setOnInsert", ...).
        if not custom_update_set or not any(custom_update_set.values()):
            await self.gateway[self.domain_identity].replace_one(
                self.__build_query__(spec), item.serialize(), upsert=upsert
            )
            return
        await self.gateway[self.domain_identity].update_one(
            self.__build_query__(spec), custom_update_set, upsert=upsert
        )

    async def update_custom(
            self,
            spec: QueryUnit,
            custom_update_set: Dict = None
    ):
        await self.gateway[self.domain_identity].update_many(self.__build_query__(spec), custom_update_set)

    async def update_matching(
            self,
            spec: QueryUnit,
            custom_update_set: Dict,
    ) -> Optional[BaseDomain]:
        """Apply an update operator to one document while it matches the spec, in one atomic step.

        Args:
            spec: the conditions the document must meet at the moment of the write.
            custom_update_set: the update operators ("$set", "$inc", ...).

        Returns:
            The document as updated, None when no document matched (nothing was written).
        """
        result = await self.gateway[self.domain_identity].find_one_and_update(
            self.__build_query__(spec), custom_update_set, return_document=ReturnDocument.AFTER
        )
        return self.instance.model_validate(result) if result else None

    async def list(
            self,
            spec: QueryUnit = None,
            sort: List[tuple] = None,
            limit: int = 0,
            skip: int = 0,
    ) -> "List[BaseDomain]":
        query = self.__build_query__(spec) if spec else {}
        cursor = self.gateway[self.domain_identity].find(query, sort=sort).limit(limit).skip(skip)
        return [self.instance.model_validate(i) async for i in cursor]

    async def get_single(
            self,
            spec: QueryUnit = None,
            sort: List[tuple] = None,
    ) -> Optional[BaseDomain]:
        query = self.__build_query__(spec) if spec else {}
        result = await self.gateway[self.domain_identity].find_one(query, sort=sort)
        result = self.instance.model_validate(result) if result else result
        return result

    async def aggregate(self, spec: AggregateQueryUnit) -> "List[BaseDomain]":
        result = list(
            await self.gateway[self.domain_identity].aggregate(self.__build_aggregation_query__(spec))
        )
        return [self.instance.model_validate(i) for i in result]

    async def count(self, spec: QueryUnit) -> int:
        query = self.__build_query__(spec)
        result = int(await self.gateway[self.domain_identity].count_documents(query))
        return result

    @staticmethod
    def __build_query__(spec: QueryUnit) -> dict:
        if not isinstance(spec, QueryUnit):
            raise ApplicationError(message="[REPO] Incorrect specification instance")
        return spec.build_query()

    @staticmethod
    def __build_aggregation_query__(spec: AggregateQueryUnit) -> list:
        if not isinstance(spec, AggregateQueryUnit):
            raise ApplicationError(message="[REPO] Incorrect specification instance for aggregation")
        return spec.build_query()
