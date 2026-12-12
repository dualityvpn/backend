from sdk.security.model import Token
from model.account.account import DevicePlatform
from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class AddDeviceIDRequest(BaseUseCaseRequest):
    platform: DevicePlatform
    device_id: str = Field(..., description='The device id.')
    token: Token = Field(description="Access token")
