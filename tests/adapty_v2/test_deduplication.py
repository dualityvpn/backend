"""
What DeduplicationService stores for a processed webhook event.

The record is the audit trail of what was applied, so its shape is pinned here.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest


from tests.adapty_v2 import lifetime_matrix as lm
from tests.adapty_v2.adapty_fakes import build_event
from usecases.api.subscription.adapty_v2.validators import deduplication

UTC = timezone.utc


@pytest.fixture
def collection(monkeypatch):
    """The Mongo collection behind the service."""
    collection = MagicMock()
    collection.insert_one = AsyncMock()
    gateway = MagicMock()
    gateway.__getitem__.return_value = collection
    monkeypatch.setattr(deduplication, "get_db_gateway", lambda **kwargs: gateway)
    return gateway, collection


@pytest.mark.asyncio
class TestMarkAsProcessed:

    async def test_record_of_a_webhook_event(self, collection):
        gateway, collection = collection
        user_id = uuid4()
        event_type, props = lm.ALL_EVENTS["subscription_renewed"]
        event = build_event(event_type, user_id, **props)
        result = {"action_taken": "renewed", "warnings": []}
        before = datetime.now(UTC)

        await deduplication.DeduplicationService().mark_as_processed(event, result)

        gateway.__getitem__.assert_called_with("adapty_processed_events")
        (record,) = collection.insert_one.await_args.args
        assert record["event_id"] == event.event_properties.profile_event_id
        assert record["user_id"] == str(user_id)
        assert record["event_type"] == "subscription_renewed"
        assert before <= record["processed_at"] <= datetime.now(UTC)
        assert record["original_event_datetime"] == event.event_datetime
        assert record["vendor_product_id"] == props["vendor_product_id"]
        assert record["processing_result"] == result
        # The TTL index removes webhook records 30 days after they were written.
        assert timedelta(0) <= record["expires_at"] - record["processed_at"] - timedelta(days=30) < timedelta(seconds=1)

    async def test_record_without_a_processing_result(self, collection):
        _, collection = collection
        event_type, props = lm.ALL_EVENTS["subscription_renewed"]

        await deduplication.DeduplicationService().mark_as_processed(build_event(event_type, uuid4(), **props))

        assert collection.insert_one.await_args.args[0]["processing_result"] == {}


@pytest.mark.asyncio
class TestWhatCountsAsADuplicate:
    """One webhook is one (profile_event_id, event type): Adapty reuses the id across the types of one event."""

    @staticmethod
    def event(event_type_name: str, profile_event_id: str = "pe-1", user_id=None):
        event_type, props = lm.ALL_EVENTS[event_type_name]
        return build_event(event_type, user_id or USER, **{**props, "profile_event_id": profile_event_id})

    async def test_another_type_with_the_same_profile_event_id_is_not_a_duplicate(self, collection):
        gateway, collection = collection
        records = []
        collection.insert_one = AsyncMock(side_effect=records.append)
        collection.find_one = AsyncMock(side_effect=lambda q: next(
            (r for r in records if all(r.get(k) == v for k, v in q.items())), None))
        service = deduplication.DeduplicationService()
        first, second = self.event("subscription_renewed"), self.event("subscription_expired")
        await service.mark_as_processed(first)
        assert await service.is_duplicate(first) is True
        assert await service.is_duplicate(second) is False
        assert await deduplication.DeduplicationService().is_duplicate(second) is False, "nor from the database"


USER = uuid4()
