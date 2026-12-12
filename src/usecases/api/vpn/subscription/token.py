import re
import secrets

from model.account import UserAccount
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.web.public_url import public_base_url
from usecases.api.auth.base import BaseAuthUseCase
from usecases.storage.shortcuts import get_user_storage, set_user_fields

# Shape of a token; anything else is refused without a database lookup.
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
SUBSCRIPTION_PATH = "/v1/sub"
XRAY_JSON_QUERY = "?format=json"


class SubscriptionToken:
    """
    The secret in an account's subscription URL.

    Whoever has the URL gets the account's VPN credentials, without logging in:
    the token is 256 random bits, is never logged, and can be replaced (rotated),
    which makes the old URL unknown at once.
    """

    @staticmethod
    def new() -> str:
        return secrets.token_urlsafe(32)

    @classmethod
    async def find_user(cls, token: str) -> UserAccount | None:
        if not token or not TOKEN_PATTERN.fullmatch(token):
            return None
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"subscription_token": token}))
        spec.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=spec)

    @classmethod
    async def ensure(cls, user: UserAccount) -> str:
        """The account's token; created when it has none (two parallel first requests get the same one)."""
        if user.subscription_token:
            return user.subscription_token
        await set_user_fields(user.uuid, {"subscription_token": cls.new()}, where={"subscription_token": None})
        stored: UserAccount | None = await BaseAuthUseCase.find_user_by_uuid(user.uuid)
        user.subscription_token = stored.subscription_token if stored else None
        return user.subscription_token

    @classmethod
    async def rotate(cls, user: UserAccount) -> str:
        """Replace the token. The previous subscription URL stops resolving."""
        token: str = cls.new()
        await set_user_fields(user.uuid, {"subscription_token": token})
        user.subscription_token = token
        return token

    @classmethod
    def url(cls, token: str, xray_json: bool = False) -> str:
        """
        Args:
            token: The account's subscription token
            xray_json: The URL that always answers with full xray JSON configs,
                for an Xray-core client the endpoint does not recognise by itself
        """
        return f"{public_base_url()}{SUBSCRIPTION_PATH}/{token}{XRAY_JSON_QUERY if xray_json else ''}"
