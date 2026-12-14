import pytest
from datetime import datetime, UTC, timedelta
from uuid import uuid4
from adapters.adapty.event import EventModel, AdaptyEventType, EventProperties
from tests.fakes.catalog import PREMIUM_MONTH
from usecases.api.subscription.adapty_v2.validators.event_validator import EventValidator, ValidationError


class TestEventValidator:
    """Test event validation logic."""
    
    def create_valid_event(self, event_type: AdaptyEventType = AdaptyEventType.SUBSCRIPTION_STARTED) -> EventModel:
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
            event_type=event_type,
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
    
    def test_valid_event_passes_validation(self):
        """Test that valid events pass validation."""
        event = self.create_valid_event()
        errors = EventValidator.validate_event(event)
        assert len(errors) == 0
    
    def test_missing_customer_user_id_fails(self):
        """Test that missing customer_user_id fails validation."""
        event = self.create_valid_event()
        event.customer_user_id = ""
        
        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("customer_user_id is required" in error for error in errors)
    
    def test_invalid_uuid_fails(self):
        """Test that invalid UUID fails validation."""
        event = self.create_valid_event()
        event.customer_user_id = "invalid-uuid"
        
        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("must be a valid UUID" in error for error in errors)
    
    def test_missing_profile_event_id_fails(self):
        """Test that missing profile_event_id fails validation."""
        event = self.create_valid_event()
        event.event_properties.profile_event_id = ""
        
        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("profile_event_id is required" in error for error in errors)
    
    def test_subscription_event_without_expires_at_fails(self):
        """Test that subscription events without expires_at fail validation."""
        event = self.create_valid_event(AdaptyEventType.SUBSCRIPTION_STARTED)
        event.event_properties.subscription_expires_at = None
        
        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("subscription_expires_at is required" in error for error in errors)
    
    def test_purchase_event_without_product_id_fails(self):
        """Test that purchase events without product_id fail validation."""
        event = self.create_valid_event(AdaptyEventType.NON_SUBSCRIPTION_PURCHASE)
        event.event_properties.vendor_product_id = None
        
        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("vendor_product_id is required" in error for error in errors)
    
    def test_invalid_product_id_fails(self):
        """Test that invalid product_id fails validation."""
        event = self.create_valid_event(AdaptyEventType.NON_SUBSCRIPTION_PURCHASE)
        event.event_properties.vendor_product_id = "invalid_product"

        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("Unknown product" in error for error in errors)
    
    def test_validate_and_raise_with_valid_event(self):
        """Test that validate_and_raise doesn't raise for valid events."""
        event = self.create_valid_event()
        # Should not raise
        EventValidator.validate_and_raise(event)
    
    def test_validate_and_raise_with_invalid_event(self):
        """Test that validate_and_raise raises for invalid events."""
        event = self.create_valid_event()
        event.customer_user_id = ""
        
        with pytest.raises(ValidationError):
            EventValidator.validate_and_raise(event)
    
    def test_is_processable_event_for_known_events(self):
        """Test that known events are processable."""
        known_events = [
            AdaptyEventType.SUBSCRIPTION_STARTED,
            AdaptyEventType.TRIAL_STARTED,
            AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            AdaptyEventType.SUBSCRIPTION_EXPIRED
        ]
        
        for event_type in known_events:
            event = self.create_valid_event(event_type)
            assert EventValidator.is_processable_event(event) == True