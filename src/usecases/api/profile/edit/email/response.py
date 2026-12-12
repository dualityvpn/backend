from pydantic import Field
from sdk.usecase.response import BaseUseCaseResponseData


class ChangeEmailResponse(BaseUseCaseResponseData):
    pending: bool = Field(description="The new address is used once the change is approved from the email sent about it")


class ConfirmEmailChangeResponse(BaseUseCaseResponseData):
    pass
