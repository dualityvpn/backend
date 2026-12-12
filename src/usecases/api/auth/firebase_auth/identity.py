from pydantic import BaseModel, Field


class FirebaseIdentity(BaseModel):
    """Who a verified Firebase ID token says the caller is."""

    uid: str = Field(description="Firebase user id")
    email: str = Field(description="E-mail of the sign-in, trimmed and lowercased")
    email_verified: bool = Field(
        default=False,
        description="Whether the sign-in provider vouches that the caller owns the e-mail",
    )
