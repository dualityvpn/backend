from sdk.usecase.response import BaseUseCaseResponseData
from pydantic import Field

class AcceptTermsResponse(BaseUseCaseResponseData):
    is_accepted_tos: bool = Field(description="Is accepted terms of service", default=False)
    is_accepted_privacy_policy: bool = Field(description="Is accepted privacy policy", default=False) 