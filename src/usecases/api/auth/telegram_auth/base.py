import secrets
from typing import NamedTuple

from adapters.telegram import get_herald
from model.account import UserAccount
from model.account.account import telegram_placeholder_email, valid_signup_source
from sdk.lock import Lock
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import ApplicationError
from settings import Settings
from usecases.api.auth.base import BaseAuthUseCase
from usecases.storage.lock import DMELock
from usecases.storage.shortcuts import get_user_storage, set_user_fields

from .request import PolicyAcceptance


class EnsuredAccount(NamedTuple):
    user: UserAccount
    created: bool


class BaseTelegramAuthUseCase(BaseAuthUseCase):
    """Find or create the Duality account of a Telegram user."""

    @classmethod
    async def find_user_by_telegram_id(cls, telegram_id: int) -> UserAccount | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"telegram_id": telegram_id}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=q)

    @classmethod
    async def find_deactivated_account(cls, telegram_id: int) -> UserAccount | None:
        """The most recent deactivated account of a Telegram user, if they had one."""
        q = AndQueryUnit()
        q.add(QueryBuilder({"telegram_id": telegram_id}))
        q.add(QueryBuilder({"is_active": False}))
        return await get_user_storage().get_single(spec=q, sort=[("joined_on", -1)])

    async def find_or_create_account(
            self,
            telegram_id: int,
            language_code: str | None,
            acceptance: PolicyAcceptance,
            signup_source: str | None = None,
    ) -> EnsuredAccount:
        """
        The account of a Telegram user; created when they have none (not gated by SIGNUP_ENABLED).

        Raises:
            ApplicationError: If the account is being created by a parallel request
        """
        lock: Lock = DMELock.create_lock(
            resource=f"telegramAccount:{telegram_id}",
            timeout=30,
            blocking=True,
            blocking_timeout=10,
        )
        async with lock as _lock:
            if not await _lock.owned():
                raise ApplicationError(status=409, message="Account is being created, retry")
            user: UserAccount | None = await self.find_user_by_telegram_id(telegram_id)
            signup_source = valid_signup_source(signup_source)
            if not user:
                return EnsuredAccount(await self.create_account(telegram_id, language_code, acceptance, signup_source),
                                      created=True)
            await self.remember(user, language_code, acceptance)
            await self.remember_source(user, signup_source)
            return EnsuredAccount(user, created=False)

    async def create_account(
            self,
            telegram_id: int,
            language_code: str | None,
            acceptance: PolicyAcceptance,
            signup_source: str | None,
    ) -> UserAccount:
        """A new free account with a placeholder email; a returning Telegram user gets no second welcome package."""
        user = UserAccount.new(
            email=telegram_placeholder_email(telegram_id),
            # Nobody knows it: the account is entered through Telegram only.
            plain_password=secrets.token_urlsafe(32),
            must_complete_challenge=False,
            telegram_id=telegram_id,
            language_code=language_code,
            signup_source=signup_source,
            is_accepted_tos=acceptance.is_accepted_tos,
            is_accepted_privacy_policy=acceptance.is_accepted_privacy_policy,
            is_accepted_bandwidth_policy=acceptance.is_accepted_bandwidth_policy,
        )
        previous: UserAccount | None = await self.find_deactivated_account(telegram_id)
        await get_user_storage().create(user)
        await self.account_registered(user)
        gets_welcome_package: bool = Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED and previous is None
        if gets_welcome_package:
            await self.give_welcome_package(user)
        await get_herald().send_server_event(
            f"signed up"
            f"\nconfirmation challenged: no:telegram"
            f"\nsource: {signup_source or '-'}"
            f"\nreturning: {previous.uuid if previous else 'no'}"
            f"\n{user.uuid}"
        )
        return user

    @classmethod
    async def remember(
            cls,
            user: UserAccount,
            language_code: str | None,
            acceptance: PolicyAcceptance,
    ) -> None:
        """Store the policies accepted now and a changed language of an existing account."""
        newly_accepted: list[str] = user.legal_info.accept(
            tos=acceptance.is_accepted_tos,
            privacy_policy=acceptance.is_accepted_privacy_policy,
            bandwidth_policy=acceptance.is_accepted_bandwidth_policy,
        )
        changes: dict = {f"legal_info.{flag}": True for flag in newly_accepted}
        if language_code and language_code != user.language_code:
            user.language_code = language_code
            changes["language_code"] = language_code
        if not changes:
            return
        await set_user_fields(user.uuid, changes)

    @classmethod
    async def remember_source(cls, user: UserAccount, signup_source: str | None) -> None:
        """Store the first acquisition source of an account that has none; never replaced."""
        if not signup_source or user.signup_source:
            return
        await set_user_fields(user.uuid, {"signup_source": signup_source}, where={"signup_source": None})
        user.signup_source = signup_source
