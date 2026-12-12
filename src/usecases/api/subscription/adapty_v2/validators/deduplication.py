import logging
import asyncio
from datetime import datetime, timedelta, UTC
from typing import Optional, Set
from uuid import UUID
from sdk.storage import get_db_gateway
from settings import Settings
from adapters.adapty.event import AdaptyEventType, EventModel
from sdk.usecase.use_case import ApplicationError

logger = logging.getLogger(__name__)


class DeduplicationError(ApplicationError):
    """Error raised when duplicate event is detected."""
    pass


class DeduplicationService:
    """Service for preventing duplicate event processing."""

    COLLECTION_NAME = "adapty_processed_events"
    # TTL index - expire records after 30 days to prevent collection growth
    RECORD_TTL = timedelta(days=30)

    def __init__(self):
        self._db = get_db_gateway(**Settings.MONGO_DATABASE)
        self._memory_cache: Set[str] = set()
        self._cache_last_clear = datetime.now(UTC)
        self._cache_clear_interval = timedelta(minutes=30)
    
    @staticmethod
    def cache_key(event: EventModel) -> str:
        return f"{event.event_properties.profile_event_id}:{event.event_type.value}"

    async def is_duplicate(self, event: EventModel) -> bool:
        """
        Check if an event has already been processed.

        An event is one webhook: its ``profile_event_id`` and its type. Adapty
        sends several webhooks for one profile event with the same
        ``profile_event_id`` (a custom-store purchase: ``access_level_updated``
        and ``non_subscription_purchase``); each of them is processed once.

        Args:
            event: The event to check

        Returns:
            True if the event is a duplicate
        """
        key = self.cache_key(event)

        # Quick memory cache check first
        if key in self._memory_cache:
            return True

        # Check database
        existing = await self._db[self.COLLECTION_NAME].find_one({
            "event_id": event.event_properties.profile_event_id,
            "user_id": event.customer_user_id,
            "event_type": event.event_type.value,
        })

        if existing:
            # Add to memory cache for faster future lookups
            self._memory_cache.add(key)
            return True

        return False
    
    @staticmethod
    def build_record(
        event_id: str,
        user_id: str,
        event_type: AdaptyEventType,
        processed_at: datetime,
        processing_result: Optional[dict] = None,
        original_event_datetime: Optional[datetime] = None,
        vendor_product_id: Optional[str] = None,
        ttl: Optional[timedelta] = None,
        **extra,
    ) -> dict:
        """
        Build the record kept for one processed event.

        Args:
            event_id: Unique id of the event
            user_id: The user the event is about
            event_type: The event type
            processed_at: When the event was processed
            processing_result: Optional result data from processing
            original_event_datetime: When the event happened, if it came from Adapty
            vendor_product_id: The product of the event, if any
            ttl: How long to keep the record; None keeps it for good (no
                ``expires_at`` for the TTL index to act on)
            extra: Further fields of the record

        Returns:
            The record to insert
        """
        record = {
            "event_id": event_id,
            "user_id": user_id,
            "event_type": event_type.value,
            "processed_at": processed_at,
            "original_event_datetime": original_event_datetime,
            "vendor_product_id": vendor_product_id,
            "processing_result": processing_result or {},
            **extra,
        }
        if ttl is not None:
            record["expires_at"] = processed_at + ttl
        return record

    async def mark_as_processed(
        self, 
        event: EventModel, 
        processing_result: Optional[dict] = None
    ) -> None:
        """
        Mark an event as processed to prevent future duplicates.
        
        Args:
            event: The processed event
            processing_result: Optional result data from processing
        """
        event_id = event.event_properties.profile_event_id
        
        # Create record of processed event
        record = self.build_record(
            event_id=event_id,
            user_id=event.customer_user_id,
            event_type=event.event_type,
            processed_at=datetime.now(UTC),
            processing_result=processing_result,
            original_event_datetime=event.event_datetime,
            vendor_product_id=event.event_properties.vendor_product_id,
            ttl=self.RECORD_TTL,
        )
        
        try:
            await self._db[self.COLLECTION_NAME].insert_one(record)
            # Add to memory cache
            self._memory_cache.add(self.cache_key(event))
            
            # Periodically clear memory cache to prevent unbounded growth
            await self._maybe_clear_cache()
            
        except Exception as e:
            # Log error but don't fail processing for deduplication storage issues
            logger.warning("Failed to mark event as processed (%s)", type(e).__name__)
    
    async def _maybe_clear_cache(self) -> None:
        """Clear memory cache periodically to prevent memory growth."""
        now = datetime.now(UTC)
        if now - self._cache_last_clear > self._cache_clear_interval:
            self._memory_cache.clear()
            self._cache_last_clear = now
    
    async def check_and_mark_duplicate(self, event: EventModel) -> None:
        """
        Check for duplicate and raise error if found.
        
        Args:
            event: The event to check
            
        Raises:
            DeduplicationError: If the event is a duplicate
        """
        if await self.is_duplicate(event):
            raise DeduplicationError(
                status=409,
                message=f"Event {event.event_properties.profile_event_id} has already been processed"
            )
    
    async def get_processing_history(
        self, 
        user_id: UUID, 
        limit: int = 50
    ) -> list[dict]:
        """
        Get processing history for a user.
        
        Args:
            user_id: The user ID to get history for
            limit: Maximum number of records to return
            
        Returns:
            List of processing records
        """
        cursor = self._db[self.COLLECTION_NAME].find(
            {"user_id": str(user_id)}
        ).sort("processed_at", -1).limit(limit)
        
        return [doc async for doc in cursor]
    
    @classmethod
    async def create_indexes(cls) -> None:
        """Create necessary database indexes for performance."""
        service = cls()
        collection = service._db[cls.COLLECTION_NAME]
        
        # Compound index for fast duplicate checking: one record per webhook
        # (several webhook types share one profile_event_id)
        await collection.create_index([
            ("event_id", 1),
            ("user_id", 1),
            ("event_type", 1),
        ], unique=True)
        
        # TTL index for automatic cleanup
        await collection.create_index("expires_at", expireAfterSeconds=0)
        
        # Index for user history queries
        await collection.create_index([
            ("user_id", 1),
            ("processed_at", -1)
        ])