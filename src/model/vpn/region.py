from uuid import UUID
from sdk.domain import BaseDomain


class VPNRegion(BaseDomain):
    id: UUID
    country_code: str
    is_premium: bool
    is_available: bool
    servers: list[UUID]

    @classmethod
    def identity(cls) -> str:
        return "regions"
