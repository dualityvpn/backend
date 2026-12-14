import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from uuid import uuid4

from adapters.notifications.apple_adapter import AppleNotificationsAdapter
from adapters.notifications.models import PushNotification, SilentPushNotification, DevicePlatform, SilentPushEventType


@pytest.fixture
def apple_adapter():
    """Fixture for AppleNotificationsAdapter"""
    with patch('aioapns.APNs.__init__', return_value=None):
        return AppleNotificationsAdapter(
            key="test_key", key_id="test_id", team_id="test_team",
            topic="test_topic", is_sandbox=True
        )


@pytest.fixture
def push_notification():
    """Fixture for PushNotification"""
    return PushNotification(
        account=uuid4(),
        device_id="ios_device_token_123",
        title="Test iOS Notification",
        message="This is a test iOS message",
        platform=DevicePlatform.IOS
    )


@pytest.fixture
def silent_push_notification():
    """Fixture for SilentPushNotification"""
    return SilentPushNotification(
        device_id="ios_device_token_123",
        event_type=SilentPushEventType.ACCOUNT_UPDATED,
        platform=DevicePlatform.IOS
    )


@pytest.mark.asyncio
async def test_send_push_notification_success(apple_adapter, push_notification):
    """Test successful sending of push notification via APNS"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        mock_send.return_value = MagicMock()

        result = await apple_adapter.send(push_notification)

        assert result is not None
        mock_send.assert_called_once()

        # Verify the notification request structure
        call_args = mock_send.call_args[0][0]
        assert call_args.device_token == "ios_device_token_123"
        assert call_args.message["aps"]["alert"]["title"] == "Test iOS Notification"
        assert call_args.message["aps"]["alert"]["body"] == "This is a test iOS message"
        assert call_args.message["aps"]["sound"] == "default"


@pytest.mark.asyncio
async def test_send_push_notification_failure(apple_adapter, push_notification):
    """Test failure when sending push notification via APNS"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        mock_send.side_effect = Exception("APNS error")

        with pytest.raises(Exception) as exc_info:
            await apple_adapter.send(push_notification)

        assert "APNS error" in str(exc_info.value)
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_send_silent_push_notification_success(apple_adapter, silent_push_notification):
    """Test successful sending of silent push notification via APNS"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        mock_send.return_value = MagicMock()

        result = await apple_adapter.send_silent(silent_push_notification)

        assert result is not None
        mock_send.assert_called_once()

        # Verify the notification request structure
        call_args = mock_send.call_args[0][0]
        assert call_args.device_token == "ios_device_token_123"
        assert call_args.message["aps"]["content-available"] == 1
        assert call_args.message["data"]["key"] == "accountUpdated"


@pytest.mark.asyncio
async def test_send_silent_push_notification_failure(apple_adapter, silent_push_notification):
    """Test failure when sending silent push notification via APNS"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        mock_send.side_effect = Exception("APNS silent error")

        with pytest.raises(Exception) as exc_info:
            await apple_adapter.send_silent(silent_push_notification)

        assert "APNS silent error" in str(exc_info.value)
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_send_with_different_event_types(apple_adapter):
    """Test sending silent notifications with different event types"""
    event_types = [
        SilentPushEventType.USAGE_SUSPENDED,
        SilentPushEventType.ACCOUNT_UPDATED,
        SilentPushEventType.LIMIT_UPDATED
    ]

    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        mock_send.return_value = MagicMock()

        for event_type in event_types:
            silent_push = SilentPushNotification(
                device_id="ios_token",
                event_type=event_type,
                platform=DevicePlatform.IOS
            )

            await apple_adapter.send_silent(silent_push)

            # Check the last call
            call_args = mock_send.call_args[0][0]
            assert call_args.message["data"]["key"] == event_type.value


def test_apple_adapter_initialization():
    """Test AppleNotificationsAdapter initialization"""
    with patch('aioapns.APNs.__init__', return_value=None):
        adapter = AppleNotificationsAdapter(
            key="test_key_content",
            key_id="test_key_id",
            team_id="test_team_id",
            topic="test_topic",
            is_sandbox=False
        )

        from aioapns import APNs
        assert adapter is not None
        assert isinstance(adapter, APNs)


@pytest.mark.asyncio
async def test_notification_request_structure_regular(apple_adapter, push_notification):
    """Test the structure of regular notification requests"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        await apple_adapter.send(push_notification)

        call_args = mock_send.call_args[0][0]

        # Verify device token
        assert call_args.device_token == push_notification.device_id

        # Verify message structure
        message = call_args.message
        assert "aps" in message
        assert "alert" in message["aps"]
        assert "title" in message["aps"]["alert"]
        assert "body" in message["aps"]["alert"]
        assert "sound" in message["aps"]

        # Verify content
        assert message["aps"]["alert"]["title"] == push_notification.title
        assert message["aps"]["alert"]["body"] == push_notification.message
        assert message["aps"]["sound"] == "default"


@pytest.mark.asyncio
async def test_notification_request_structure_silent(apple_adapter, silent_push_notification):
    """Test the structure of silent notification requests"""
    with patch('aioapns.APNs.send_notification', new_callable=AsyncMock) as mock_send:
        await apple_adapter.send_silent(silent_push_notification)

        call_args = mock_send.call_args[0][0]

        # Verify device token
        assert call_args.device_token == silent_push_notification.device_id

        # Verify message structure
        message = call_args.message
        assert "aps" in message
        assert "data" in message
        assert "content-available" in message["aps"]
        assert "key" in message["data"]

        # Verify content
        assert message["aps"]["content-available"] == 1
        assert message["data"]["key"] == silent_push_notification.event_type.value


def test_apple_adapter_inheritance():
    """Test that AppleNotificationsAdapter properly inherits from APNs"""
    with patch('aioapns.APNs.__init__', return_value=None):
        from aioapns import APNs
        adapter = AppleNotificationsAdapter(
            key="test_key",
            key_id="test_key_id",
            team_id="test_team_id",
            topic="test_topic",
            is_sandbox=True
        )

        assert isinstance(adapter, APNs)