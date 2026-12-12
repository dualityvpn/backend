from uuid import UUID
from pydantic import Field
from sdk.usecase import BaseUseCaseResponseData
from sdk.xtls.models import XTLSConfig


class VPNGetConfigV3Response(XTLSConfig, BaseUseCaseResponseData):
    config_id: UUID = Field(description="Configuration id for monitoring and reports")

