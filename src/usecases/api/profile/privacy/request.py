from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from pydantic import Field


class AcceptTermsRequest(BaseUseCaseRequest):
    is_accepted_tos: bool = Field(description="Is accepted terms of service")
    is_accepted_privacy_policy: bool = Field(description="Is accepted privacy policy")
    is_accepted_bandwidth_policy: bool = Field(description="Is accepted bandwidth policy")
    token: Token = Field(description="Access token")
