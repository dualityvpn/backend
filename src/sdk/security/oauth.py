from typing import Self

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, SecurityScopes
from jwt import DecodeError, ExpiredSignatureError
from pydantic import ValidationError

from .exceptions import AccessTokenExpiredError, AccessTokenNotValidError, ForbiddenError
from .model import Token

oauth2_scheme = HTTPBearer(auto_error=False)


class JWTTokenGetter:
    def __init__(self: Self, secret: str) -> None:
        self.secret = secret

    async def __call__(
        self: Self,
        security_scopes: SecurityScopes,
        token: HTTPAuthorizationCredentials | None = Depends(oauth2_scheme),
    ) -> Token:
        if not token:
            raise AccessTokenNotValidError
        try:
            token_data = jwt.decode(token.credentials, self.secret, verify=True, algorithms=["HS256"])
        except DecodeError as err:
            raise AccessTokenNotValidError from err
        except ExpiredSignatureError as err:
            raise AccessTokenExpiredError from err

        # expires already checked in jwt.decode
        # check is scope exists in available scopes
        if security_scopes.scopes:
            resource_scopes = set(security_scopes.scopes)
            token_scopes = set(token_data.get("scopes", []))
            if not token_scopes.issuperset(resource_scopes):
                raise ForbiddenError
        try:
            token_obj = Token(**token_data, jwt_string=token.credentials)
        except ValidationError as err:
            raise AccessTokenNotValidError from err
        return token_obj
