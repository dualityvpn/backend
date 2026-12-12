from datetime import datetime
from pydantic import BaseModel
from sdk.usecase.response import BaseUseCaseResponseData


class TrafficInfo(BaseModel):
    current_usage: int
    max_usage: int | None
    next_reset: datetime | None


class GetLimitsResponse(BaseUseCaseResponseData):
    is_online: bool
    is_suspended: bool
    limits: TrafficInfo
