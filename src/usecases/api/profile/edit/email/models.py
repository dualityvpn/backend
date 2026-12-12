from typing import ClassVar

from pydantic import Field

from sdk.security.confirmation import PendingConfirmation


class PendingEmailChange(PendingConfirmation):
    """Stored in Redis until the change is approved."""

    KIND: ClassVar[str] = "emailChange"

    current_email: str = Field(description="The account's email when the change was asked")
    email: str = Field(description="New email address")
