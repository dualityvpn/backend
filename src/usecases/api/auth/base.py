import re
import string
import random
import jwt
from uuid import UUID
from time import time
from model.account import UserAccount, AccessScopes, UserSession
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder, QueryUnit
from sdk.usecase.use_case import BaseUseCase
from usecases.storage.shortcuts import get_session_storage, get_user_storage
from settings import Settings


class BaseAuthUseCase(BaseUseCase):

    @property
    def user_granted_scopes(self) -> list[AccessScopes]:
        return [
            AccessScopes.profile_write,
            AccessScopes.profile_read,
            AccessScopes.vpn
        ]

    @classmethod
    def create_access_token(cls, user_id: UUID, scopes: list[AccessScopes]) -> str:
        payload = dict(
            jti=''.join(random.choice(string.digits) for _ in range(10)),
            user_id=str(user_id),
            scopes=[s.value for s in scopes],
            exp=time() + 60 * 60 * 12
        )
        return jwt.encode(payload, Settings.JWT_SECRET, 'HS256')

    @classmethod
    def create_refresh_token(cls, session_id: UUID) -> str:
        payload = dict(
            jti=''.join(random.choice(string.digits) for _ in range(10)),
            session_id=str(session_id),
            scopes=[AccessScopes.refresh_scope.value],
            exp=time() + 60 * 60 * 24 * 30
        )
        return jwt.encode(payload, Settings.JWT_SECRET, 'HS256')

    @classmethod
    async def find_user_by_email(cls, email: str) -> UserAccount:
        # Escaped and anchored: a raw email used as a regex ("user+tag@x.com")
        # fails to match itself and matches substrings ("ann@x.com" ~ "joann@x.com").
        # Whitespace around the stored address is allowed: some accounts were stored with it.
        q = AndQueryUnit()
        q.add(QueryBuilder({"email": {"$regex": rf"^\s*{re.escape(email)}\s*$", "$options": "i"}}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=q)

    @classmethod
    async def find_user_by_uuid(cls, uuid: UUID) -> UserAccount:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(uuid)}))
        return await get_user_storage().get_single(spec=q)
    
    @classmethod
    async def find_user_by_firebase_uid(cls, uid: str) -> UserAccount:
        q = AndQueryUnit()
        q.add(QueryBuilder({"firebase_uid": uid}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=q)

    @classmethod
    async def find_active_session(cls, session_id: UUID) -> UserSession | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"token_uuid": str(session_id)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_session_storage().get_single(spec=q)

    @classmethod
    async def find_active_session_by_uuid(cls, session_id: UUID) -> UserSession | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(session_id)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_session_storage().get_single(spec=q)

    @classmethod
    async def find_active_sessions_by_user(cls, user_id: UUID) -> UserSession | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"user_uuid": str(user_id)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_session_storage().get_single(spec=q)

    @classmethod
    async def update_session(cls, session: UserSession):
        q = QueryUnit()
        q.add(QueryBuilder({"uuid": str(session.uuid)}))
        await get_session_storage().update(item=session, spec=q)

    @classmethod
    async def update_session_by_old_uuid(cls, session: UserSession, old: UUID):
        q = QueryUnit()
        q.add(QueryBuilder({"uuid": str(old)}))
        await get_session_storage().update(item=session, spec=q)

    async def account_registered(self, user: UserAccount) -> None:
        """
        The one hook every sign-up path calls right after it stored a NEW account.

        Best-effort follow-ups only: nothing here may fail or delay a registration.
        This is the one guard around them, the import included.
        """
        try:
            from usecases.api.subscription.adapty_profile import schedule_adapty_profile
            await schedule_adapty_profile(user.uuid)
        except Exception as e:  # noqa
            self.logger.warning(
                "account_registered: follow-up failed (%s): user_id=%s", type(e).__name__, user.uuid
            )

    @classmethod
    async def give_welcome_package(cls, user: UserAccount) -> None:
        """The welcome traffic package of a new account."""
        from interfaces.user.traffic import UserTrafficInterface
        from model.traffic.package import PackageID
        from model.traffic.catalogue import package_factory
        await UserTrafficInterface(user_id=user.uuid).add_package(package_factory(PackageID.WELCOME), as_new=True)

    @classmethod
    async def create_session(
            cls,
            user: UserAccount,
            fingerprint: str,
            scopes: list[AccessScopes]
    ) -> UserSession:
        session: UserSession = UserSession.new(
            user_uuid=user.uuid,
            fingerprint=fingerprint,
            scopes=scopes
        )
        await get_session_storage().create(item=session)
        return session
