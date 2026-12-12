from typing import ClassVar

from pydantic import Field

from sdk.security.confirmation import PendingConfirmation


class PendingPasswordReset(PendingConfirmation):
    """Stored in Redis until the reset is confirmed from the link sent to the account's email."""

    KIND: ClassVar[str] = "passwordReset"

    email: str = Field(description="The account's email when the reset was asked")
