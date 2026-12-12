import uuid
from enum import Enum
from pydantic import BaseModel


class SilentPushEventType(Enum):
    USAGE_SUSPENDED = "accountSuspended"
    ACCOUNT_UPDATED = "accountUpdated"
    LIMIT_UPDATED = "limitUpdated"


class DevicePlatform(Enum):
    IOS = "ios"
    ANDROID = "android"


class PushNotification(BaseModel):
    account: uuid.UUID
    device_id: str
    title: str
    message: str
    platform: DevicePlatform = DevicePlatform.IOS  # Default to iOS for backward compatibility


class SilentPushNotification(BaseModel):
    device_id: str
    event_type: SilentPushEventType
    platform: DevicePlatform = DevicePlatform.IOS  # Default to iOS for backward compatibility