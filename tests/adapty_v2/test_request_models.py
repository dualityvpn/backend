import pytest
from uuid import uuid4, UUID
from datetime import datetime, UTC, timedelta
from adapters.adapty.event import EventModel, AdaptyEventType, EventProperties
from tests.fakes.catalog import PREMIUM_MONTH
from usecases.api.subscription.adapty_v2.models.requests import ProcessAdaptyEventV2Request
from pydantic import ValidationError


class TestProcessAdaptyEventV2Request:
    """Test enhanced request model."""
    
    def create_valid_event(self) -> EventModel:
        """Create a valid test event."""
        return EventModel(
            profile_id='test_profile',
            customer_user_id=str(uuid4()),
            idfv='test_idfv',
            idfa=None,
            advertising_id=None,
            profile_install_datetime=datetime.now(UTC),
            email=None,
            user_agent=None,
            integration_ids=None,
            event_type=AdaptyEventType.SUBSCRIPTION_STARTED,
            event_datetime=datetime.now(UTC),
            event_properties=EventProperties(
                profile_event_id='test_event_123',
                profile_id='test_profile',
                store_country='US',
                profile_total_revenue_usd=0.0,
                environment='sandbox',
                store='app_store',
                vendor_product_id=PREMIUM_MONTH.stores.app_store,
                transaction_id='test_transaction',
                original_transaction_id='test_transaction',
                subscription_expires_at=datetime.now(UTC) + timedelta(days=30),
                access_level_id='premium'
            ),
            event_api_version=1,
            attributions={'apple_search_ads': None},
            user_attributes={}
        )
    
    def test_valid_request_creation(self):
        """Test that valid request can be created."""
        event = self.create_valid_event()
        request = ProcessAdaptyEventV2Request(event=event)
        
        assert request.event == event
        assert request.idempotency_key is None
        assert request.correlation_id is None
    
    def test_request_with_optional_fields(self):
        """Test request with optional fields."""
        event = self.create_valid_event()
        request = ProcessAdaptyEventV2Request(
            event=event,
            idempotency_key="test_key_123",
            correlation_id="test_corr_456"
        )
        
        assert request.idempotency_key == "test_key_123"
        assert request.correlation_id == "test_corr_456"
    
    def test_user_id_property(self):
        """Test user_id property extraction."""
        event = self.create_valid_event()
        user_uuid = uuid4()
        event.customer_user_id = str(user_uuid)
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.user_id == user_uuid
        assert isinstance(request.user_id, UUID)
    
    def test_event_id_property(self):
        """Test event_id property extraction."""
        event = self.create_valid_event()
        event.event_properties.profile_event_id = "unique_event_456"
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.event_id == "unique_event_456"
    
    def test_event_type_property(self):
        """Test event_type property extraction."""
        event = self.create_valid_event()
        event.event_type = AdaptyEventType.TRIAL_STARTED
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.event_type == AdaptyEventType.TRIAL_STARTED
    
    def test_vendor_product_id_property(self):
        """Test vendor_product_id property extraction."""
        event = self.create_valid_event()
        event.event_properties.vendor_product_id = "test_product_789"
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.vendor_product_id == "test_product_789"
    
    def test_subscription_expires_at_property(self):
        """Test subscription_expires_at property extraction."""
        event = self.create_valid_event()
        test_time = datetime.now(UTC)
        event.event_properties.subscription_expires_at = test_time
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.subscription_expires_at == test_time
    
    def test_is_lifetime_property(self):
        """Test is_lifetime property extraction."""
        event = self.create_valid_event()
        event.event_properties.is_lifetime = True
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.is_lifetime == True
        
        event.event_properties.is_lifetime = False
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.is_lifetime == False
        
        event.event_properties.is_lifetime = None
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.is_lifetime == False
    
    def test_access_level_id_property(self):
        """Test access_level_id property extraction."""
        event = self.create_valid_event()
        event.event_properties.access_level_id = "premium_level"
        
        request = ProcessAdaptyEventV2Request(event=event)
        assert request.access_level_id == "premium_level"
    
    def test_missing_event_fails_validation(self):
        """Test that missing event fails validation."""
        with pytest.raises(ValidationError):
            ProcessAdaptyEventV2Request()
    
    def test_event_validation_with_missing_customer_user_id(self):
        """Test event validation with missing customer_user_id."""
        event = self.create_valid_event()
        event.customer_user_id = ""
        
        with pytest.raises(ValidationError) as exc_info:
            ProcessAdaptyEventV2Request(event=event)
        
        assert "customer_user_id is required" in str(exc_info.value)
    
    def test_event_validation_with_missing_event_type(self):
        """Test event validation with missing event_type."""
        event = self.create_valid_event()
        event.event_type = None
        
        with pytest.raises(ValidationError) as exc_info:
            ProcessAdaptyEventV2Request(event=event)
        
        assert "event_type is required" in str(exc_info.value)
    
    def test_event_validation_with_missing_event_properties(self):
        """Test event validation with missing event_properties."""
        event = self.create_valid_event()
        event.event_properties = None
        
        with pytest.raises(ValidationError) as exc_info:
            ProcessAdaptyEventV2Request(event=event)
        
        assert "event_properties is required" in str(exc_info.value)