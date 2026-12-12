from uuid import UUID
from typing import Optional, List
from pydantic import BaseModel


class Token(BaseModel):
    exp: int
    jwt_string: str
    scopes: Optional[List[str]]
    user_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    exp: float
