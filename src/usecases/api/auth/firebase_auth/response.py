from pydantic import BaseModel, Field
from sdk.usecase.response import BaseUseCaseResponseData
    
class FirebaseLoginResponse(BaseUseCaseResponseData):
    access_token: str = Field(description="Access token for the user")
    refresh_token: str = Field(description="Refresh token for the user")
    token_type: str = Field(default="Bearer")
    