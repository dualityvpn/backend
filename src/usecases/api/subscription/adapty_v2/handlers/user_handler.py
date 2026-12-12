from uuid import UUID
from typing import Optional
from model.account import UserAccount
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import get_user_storage
from sdk.usecase.use_case import ApplicationError


class UserNotFoundError(ApplicationError):
    """Error when user is not found."""
    pass


class UserHandler:
    """Handles user-related operations for Adapty processing."""

    @classmethod
    async def get_user(cls, user_id: UUID) -> UserAccount:
        """
        Get user by ID with validation.

        Args:
            user_id: The user UUID

        Returns:
            The user account

        Raises:
            UserNotFoundError: If user is not found or inactive
        """
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user_id)}))
        spec.add(QueryBuilder({"is_active": True}))

        user = await get_user_storage().get_single(spec=spec)

        if not user:
            raise UserNotFoundError(
                status=404,
                message=f"User {user_id} not found or inactive"
            )

        return user
    
    @classmethod
    async def update_user(cls, user: UserAccount) -> None:
        """
        Update user in storage.

        Args:
            user: The user to update
        """
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user.uuid)}))

        await get_user_storage().update(item=user, spec=spec)

    @classmethod
    async def persist_tier_fields(cls, user: UserAccount, *fields: str) -> None:
        """
        Atomically persist only the named leaf fields of ``user.tier`` via ``$set``.

        Adapty delivers several webhooks per purchase (e.g. ``subscription_started``
        and ``access_level_updated``) that are processed concurrently with no
        per-user lock. A full-document ``replace_one`` from a snapshot read at
        handler start clobbers fields another concurrent handler just wrote (lost
        update) — e.g. ``access_level_updated`` reverting ``tier.tier`` back to FREE
        after ``subscription_started`` set SUBSCRIPTION. Writing only the leaf fields
        a handler actually changed eliminates that collision.

        Values are taken from the model's own serialized form, so the stored
        representation (int enums, ISO-string datetimes) is identical to what a full
        document write would produce.

        Args:
            user: The user whose tier fields should be persisted.
            fields: Leaf field names within ``tier`` to write (e.g. ``"tier"``,
                ``"active_until"``, ``"access_level_id"``).
        """
        if not fields:
            return

        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user.uuid)}))

        tier_doc = user.serialize()["tier"]
        update_set = {f"tier.{name}": tier_doc[name] for name in fields}

        await get_user_storage().update(
            item=user, spec=spec, custom_update_set={"$set": update_set}
        )
    
    @classmethod
    async def user_exists(cls, user_id: UUID) -> bool:
        """
        Check if user exists and is active.
        
        Args:
            user_id: The user UUID
            
        Returns:
            True if user exists and is active
        """
        try:
            await cls.get_user(user_id)
            return True
        except UserNotFoundError:
            return False