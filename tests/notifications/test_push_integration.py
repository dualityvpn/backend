import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from uuid import uuid4

from tasks.notifications.send_push import SendPushEvent, SendPushEventObserver, register_send_push_event
from adapters.notifications.models import PushNotification, DevicePlatform


class TestPushNotificationIntegration:
    """Integration tests for the complete push notification flow"""

    @pytest.mark.asyncio
    async def test_end_to_end_ios_push_flow(self):
        """Test complete iOS push notification flow from event to delivery"""
        # Create test notification
        notification = PushNotification(
            account=uuid4(),
            device_id="ios_test_token",
            title="Integration Test",
            message="End-to-end iOS test",
            platform=DevicePlatform.IOS
        )

        # Mock the Apple adapter
        with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_adapter_class:
            mock_adapter = AsyncMock()
            mock_adapter_class.return_value = mock_adapter
            mock_adapter.send = AsyncMock(return_value="ios_success")

            with patch('tasks.notifications.send_push.Settings') as mock_settings:
                mock_settings.APNS = {
                    "key": "test_key",
                    "key_id": "test_key_id",
                    "team_id": "test_team_id",
                    "topic": "test_topic",
                    "is_sandbox": True
                }

                # Create and handle event
                observer = SendPushEventObserver()
                event = SendPushEvent(data=notification)

                await observer.handle_event(event)

                # Verify adapter was called correctly
                mock_adapter_class.assert_called_once_with(**mock_settings.APNS)
                mock_adapter.send.assert_called_once_with(notification)

    @pytest.mark.asyncio
    async def test_end_to_end_android_push_flow(self):
        """Test complete Android push notification flow from event to delivery"""
        # Create test notification
        notification = PushNotification(
            account=uuid4(),
            device_id="android_test_token",
            title="Integration Test",
            message="End-to-end Android test",
            platform=DevicePlatform.ANDROID
        )

        # Mock the Android adapter
        with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_adapter_class:
            mock_adapter = AsyncMock()
            mock_adapter_class.return_value = mock_adapter
            mock_adapter.send = AsyncMock(return_value="android_success")

            # Create and handle event
            observer = SendPushEventObserver()
            event = SendPushEvent(data=notification)

            await observer.handle_event(event)

            # Verify adapter was called correctly
            mock_adapter_class.assert_called_once()
            mock_adapter.send.assert_called_once_with(notification)

    @pytest.mark.asyncio
    async def test_platform_routing_accuracy(self):
        """Test that notifications are routed to the correct platform adapter"""
        ios_notification = PushNotification(
            account=uuid4(),
            device_id="ios_token",
            title="iOS Test",
            message="iOS message",
            platform=DevicePlatform.IOS
        )

        android_notification = PushNotification(
            account=uuid4(),
            device_id="android_token",
            title="Android Test",
            message="Android message",
            platform=DevicePlatform.ANDROID
        )

        observer = SendPushEventObserver()

        # Test iOS routing
        with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_ios_adapter_class:
            with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_android_adapter_class:
                mock_ios_adapter = AsyncMock()
                mock_ios_adapter_class.return_value = mock_ios_adapter
                mock_ios_adapter.send = AsyncMock()

                mock_android_adapter = AsyncMock()
                mock_android_adapter_class.return_value = mock_android_adapter
                mock_android_adapter.send = AsyncMock()

                with patch('tasks.notifications.send_push.Settings') as mock_settings:
                    mock_settings.APNS = {}

                    # Send iOS notification
                    ios_event = SendPushEvent(data=ios_notification)
                    await observer.handle_event(ios_event)

                    # Send Android notification
                    android_event = SendPushEvent(data=android_notification)
                    await observer.handle_event(android_event)

                    # Verify correct adapters were called
                    mock_ios_adapter_class.assert_called_once()
                    mock_ios_adapter.send.assert_called_once_with(ios_notification)

                    mock_android_adapter_class.assert_called_once()
                    mock_android_adapter.send.assert_called_once_with(android_notification)

    @pytest.mark.asyncio
    async def test_background_job_enqueuing(self):
        """Test that push notifications can be enqueued as background jobs"""
        notification = PushNotification(
            account=uuid4(),
            device_id="background_test_token",
            title="Background Test",
            message="Background job test",
            platform=DevicePlatform.ANDROID
        )

        with patch('tasks.notifications.send_push.get_scheduler') as mock_get_scheduler:
            mock_scheduler = AsyncMock()
            mock_get_scheduler.return_value = mock_scheduler
            mock_scheduler.enqueue_job = AsyncMock()

            await SendPushEvent.raise_background(notification)

            # Verify job was enqueued
            mock_scheduler.enqueue_job.assert_called_once()
            call_args = mock_scheduler.enqueue_job.call_args

            assert call_args[0][0] == "SendPushEvent.raise_event"
            assert isinstance(call_args[0][1], dict)

    @pytest.mark.asyncio
    async def test_event_manager_registration(self):
        """Test that the push event can be registered with the event manager"""
        with patch('tasks.notifications.send_push.get_manager') as mock_get_manager:
            mock_manager = MagicMock()
            mock_get_manager.return_value = mock_manager

            register_send_push_event()

            # Verify registration was called
            mock_manager.register.assert_called_once()
            call_args = mock_manager.register.call_args[1]

            assert SendPushEvent in call_args['events']
            assert isinstance(call_args['handler'], SendPushEventObserver)
            assert call_args['is_type_check'] is True

    @pytest.mark.asyncio
    async def test_error_handling_and_retry_logic(self):
        """Test error handling and retry logic in event processing"""
        notification = PushNotification(
            account=uuid4(),
            device_id="retry_test_token",
            title="Retry Test",
            message="Testing retry logic",
            platform=DevicePlatform.IOS
        )

        context = {"job_try": 3}
        data = notification.model_dump(mode="json")

        with patch('tasks.notifications.send_push.get_manager') as mock_get_manager:
            mock_manager = AsyncMock()
            mock_get_manager.return_value = mock_manager
            mock_manager.raise_event = AsyncMock(side_effect=Exception("Manager error"))

            from arq import Retry
            with pytest.raises(Retry) as retry_info:
                await SendPushEvent.raise_event(context, data)

            # Verify retry logic - check that a Retry exception was raised
            assert isinstance(retry_info.value, Retry)

    @pytest.mark.asyncio
    async def test_serialization_roundtrip(self):
        """Test that notifications can be serialized and deserialized correctly"""
        original_notification = PushNotification(
            account=uuid4(),
            device_id="serialization_test_token",
            title="Serialization Test",
            message="Testing serialization",
            platform=DevicePlatform.ANDROID
        )

        # Serialize to dict (as would happen in background job)
        serialized = original_notification.model_dump(mode="json")

        # Deserialize back to object (as happens in event handler)
        deserialized = PushNotification.model_validate(serialized)

        # Verify all fields match
        assert deserialized.account == original_notification.account
        assert deserialized.device_id == original_notification.device_id
        assert deserialized.title == original_notification.title
        assert deserialized.message == original_notification.message
        assert deserialized.platform == original_notification.platform

    @pytest.mark.asyncio
    async def test_backward_compatibility_with_existing_code(self):
        """Test that existing code without platform specification still works"""
        # Simulate old notification data without platform field
        old_notification_data = {
            "account": str(uuid4()),
            "device_id": "backward_compat_token",
            "title": "Backward Compatibility Test",
            "message": "Testing backward compatibility"
        }

        # Should create notification with default iOS platform
        notification = PushNotification.model_validate(old_notification_data)
        assert notification.platform == DevicePlatform.IOS

        # Should be handled by iOS adapter
        with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_ios_adapter_class:
            mock_ios_adapter = AsyncMock()
            mock_ios_adapter_class.return_value = mock_ios_adapter
            mock_ios_adapter.send = AsyncMock()

            with patch('tasks.notifications.send_push.Settings') as mock_settings:
                mock_settings.APNS = {}

                observer = SendPushEventObserver()
                event = SendPushEvent(data=notification)

                await observer.handle_event(event)

                # Verify iOS adapter was used
                mock_ios_adapter_class.assert_called_once()
                mock_ios_adapter.send.assert_called_once_with(notification)

    @pytest.mark.asyncio
    async def test_mixed_platform_batch_processing(self):
        """Test processing multiple notifications for different platforms"""
        notifications = [
            PushNotification(
                account=uuid4(),
                device_id="ios_batch_1",
                title="iOS Batch 1",
                message="First iOS notification",
                platform=DevicePlatform.IOS
            ),
            PushNotification(
                account=uuid4(),
                device_id="android_batch_1",
                title="Android Batch 1",
                message="First Android notification",
                platform=DevicePlatform.ANDROID
            ),
            PushNotification(
                account=uuid4(),
                device_id="ios_batch_2",
                title="iOS Batch 2",
                message="Second iOS notification",
                platform=DevicePlatform.IOS
            ),
        ]

        observer = SendPushEventObserver()

        with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_ios_class:
            with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_android_class:
                mock_ios_adapter = AsyncMock()
                mock_ios_class.return_value = mock_ios_adapter
                mock_ios_adapter.send = AsyncMock()

                mock_android_adapter = AsyncMock()
                mock_android_class.return_value = mock_android_adapter
                mock_android_adapter.send = AsyncMock()

                with patch('tasks.notifications.send_push.Settings') as mock_settings:
                    mock_settings.APNS = {}

                    # Process all notifications
                    for notification in notifications:
                        event = SendPushEvent(data=notification)
                        await observer.handle_event(event)

                    # Verify call counts
                    assert mock_ios_class.call_count == 2  # Two iOS notifications
                    assert mock_android_class.call_count == 1  # One Android notification

                    assert mock_ios_adapter.send.call_count == 2
                    assert mock_android_adapter.send.call_count == 1