from uuid import UUID

from pydantic import BaseModel


class ServerStatus(BaseModel):
    """A server's health as the status service last measured it."""

    server_id: UUID
    config_id: str
    latency: int | None
    healthy: bool
    host: str | None

    @property
    def is_available(self) -> bool:
        return self.healthy
