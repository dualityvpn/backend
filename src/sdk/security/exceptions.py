from typing import Self

from fastapi import HTTPException


class BaseTokenError(HTTPException):
    def __init__(self: Self) -> None:
        super().__init__(status_code=self.status_code, detail=self.detail)


class AccessTokenExpiredError(BaseTokenError):
    status_code = 401
    detail = "The access token expired"


class AccessTokenNotValidError(BaseTokenError):
    status_code = 401
    detail = "The access token not valid"


class ForbiddenError(BaseTokenError):
    status_code = 403
    detail = "access denied"
