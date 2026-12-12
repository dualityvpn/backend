from uuid import UUID
from datetime import datetime
from model.account import UserAccount, UserSession
from sdk.usecase.use_case import BaseUseCase
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder, QueryUnit
from usecases.storage.shortcuts import get_user_storage, get_session_storage


class BaseProfileUseCase(BaseUseCase):

    @classmethod
    async def find_user(cls, user_id: UUID) -> UserAccount:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(user_id)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=q)

    @classmethod
    async def update_user(cls, user: UserAccount):
        q = QueryUnit()
        q.add(QueryBuilder({"uuid": str(user.uuid)}))
        await get_user_storage().update(item=user, spec=q)

    @classmethod
    async def update_session(cls, session: UserSession):
        q = QueryUnit()
        q.add(QueryBuilder({"uuid": str(session.uuid)}))
        await get_session_storage().update(item=session, spec=q)

    @staticmethod
    def _shift_datetime(active_until: datetime | None) -> datetime | None:
        if not active_until:
            return None
        # ios supports isodates only with microseconds
        ios_expected = active_until.replace(microsecond=500)
        ios_expected = ios_expected.replace(tzinfo=None)
        return ios_expected
