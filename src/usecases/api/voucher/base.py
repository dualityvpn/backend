"""Base use case of voucher keys: the queries and the conditional writes of the key and batch collections."""
from datetime import datetime
from uuid import UUID

from model.voucher import VoucherBatch, VoucherBatchPartner, VoucherKey, VoucherRedemption, VoucherStatus
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCase
from usecases.storage.shortcuts import get_voucher_batch_storage, get_voucher_key_storage


class BaseVoucherUseCase(BaseUseCase):
    """Base class of the voucher use cases: every read and write of the voucher collections."""

    # ==================== Keys ====================

    @classmethod
    async def find_key(cls, key: str) -> VoucherKey | None:
        """The voucher of a key in its stored form (exact match)."""
        return await get_voucher_key_storage().get_single(spec=QueryBuilder({"key": key}))

    @classmethod
    async def find_redeemed(cls, voucher_uuid: UUID) -> VoucherKey | None:
        """The voucher of this ``uuid`` while it is redeemed; None otherwise (unknown, or active again)."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(voucher_uuid)}))
        spec.add(QueryBuilder({"status": VoucherStatus.REDEEMED.value}))
        return await get_voucher_key_storage().get_single(spec=spec)

    @classmethod
    async def existing_keys(cls, keys: list[str]) -> set[str]:
        """Those of ``keys`` some voucher already has."""
        found = await get_voucher_key_storage().list(spec=QueryBuilder({"key": {"$in": keys}}))
        return {voucher.key for voucher in found}

    @classmethod
    async def create_key(cls, voucher: VoucherKey) -> None:
        await get_voucher_key_storage().create(item=voucher)

    @classmethod
    async def take_active_key(cls, key: str, user_id: UUID, redeemed_at: datetime) -> VoucherKey | None:
        """
        ACTIVE -> REDEEMED by ``user_id``, in one atomic write: of concurrent redemptions of a key one gets it.

        Returns:
            The key as redeemed; None when it is not ACTIVE (unknown, redeemed, revoked): nothing was written.
        """
        redemption = VoucherRedemption(status=VoucherStatus.REDEEMED, redeemed_at=redeemed_at, redeemed_by=user_id)
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"key": key}))
        spec.add(QueryBuilder({"status": VoucherStatus.ACTIVE.value}))
        return await get_voucher_key_storage().update_matching(
            spec=spec, custom_update_set={"$set": redemption.stored()},
        )

    @classmethod
    async def release_key(cls, voucher: VoucherKey) -> None:
        """REDEEMED -> ACTIVE again, only while it is still this redemption (its grant failed)."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(voucher.uuid)}))
        spec.add(QueryBuilder({"status": VoucherStatus.REDEEMED.value}))
        spec.add(QueryBuilder({"redeemed_by": str(voucher.redeemed_by)}))
        released = VoucherRedemption(status=VoucherStatus.ACTIVE)
        await get_voucher_key_storage().update_custom(spec=spec, custom_update_set={"$set": released.stored()})

    @classmethod
    async def record_access_until(cls, voucher: VoucherKey, access_until: datetime) -> None:
        """The end of the subscription the redemption gave, kept on the key."""
        granted = VoucherRedemption(status=voucher.status, redeemed_at=voucher.redeemed_at,
                                    redeemed_by=voucher.redeemed_by, access_until=access_until)
        await get_voucher_key_storage().update_custom(
            spec=QueryBuilder({"uuid": str(voucher.uuid)}), custom_update_set={"$set": granted.stored()},
        )

    @classmethod
    async def revoke_active_key(cls, key: str) -> VoucherKey | None:
        """ACTIVE -> REVOKED in one atomic write; None when the key is not ACTIVE."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"key": key}))
        spec.add(QueryBuilder({"status": VoucherStatus.ACTIVE.value}))
        return await get_voucher_key_storage().update_matching(
            spec=spec, custom_update_set={"$set": VoucherRedemption(status=VoucherStatus.REVOKED).stored()},
        )

    @classmethod
    async def revoke_active_keys_of(cls, batch_id: UUID) -> None:
        """Every ACTIVE key of the batch -> REVOKED; redeemed keys stay redeemed."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"batch_id": str(batch_id)}))
        spec.add(QueryBuilder({"status": VoucherStatus.ACTIVE.value}))
        await get_voucher_key_storage().update_custom(
            spec=spec, custom_update_set={"$set": VoucherRedemption(status=VoucherStatus.REVOKED).stored()},
        )

    @classmethod
    async def keys_of_batches(cls, batch_ids: list[UUID]) -> list[VoucherKey]:
        """Every key of the batches, whatever its status."""
        if not batch_ids:
            return []
        spec = QueryBuilder({"batch_id": {"$in": [str(batch_id) for batch_id in batch_ids]}})
        return await get_voucher_key_storage().list(spec=spec)

    @classmethod
    async def count_keys(cls, batch_id: UUID, status: VoucherStatus) -> int:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"batch_id": str(batch_id)}))
        spec.add(QueryBuilder({"status": status.value}))
        return await get_voucher_key_storage().count(spec=spec)

    # ==================== Batches ====================

    @classmethod
    async def create_batch(cls, batch: VoucherBatch) -> None:
        await get_voucher_batch_storage().create(item=batch)

    @classmethod
    async def find_batch(cls, batch_id: UUID) -> VoucherBatch | None:
        return await get_voucher_batch_storage().get_single(spec=QueryBuilder({"batch_id": str(batch_id)}))

    @classmethod
    async def batches_of_partner(cls, campaign_id: str) -> list[VoucherBatch]:
        """The batches given to the partner campaign, the latest given first."""
        return await get_voucher_batch_storage().list(spec=QueryBuilder({"partner_campaign_id": campaign_id}),
                                                      sort=[("partner_assigned_at", -1)])

    @classmethod
    async def give_batch_to_partner(cls, batch_id: UUID, campaign_id: str, at: datetime) -> VoucherBatch | None:
        """
        The batch given to the partner campaign, in one conditional write: only while it is given to no partner or
        to this one already (then it stays as it was given). None when it is another partner's: nothing was written.
        """
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"batch_id": str(batch_id)}))
        spec.add(QueryBuilder({"partner_campaign_id": None}))
        given = VoucherBatchPartner(partner_campaign_id=campaign_id, partner_assigned_at=at)
        updated = await get_voucher_batch_storage().update_matching(spec=spec,
                                                                    custom_update_set={"$set": given.stored()})
        if updated is not None:
            return updated
        batch = await cls.find_batch(batch_id)
        return batch if batch is not None and batch.partner_campaign_id == campaign_id else None

    @classmethod
    async def take_batch_from_partner(cls, batch_id: UUID) -> VoucherBatch | None:
        """The batch given to no partner any more; None when there is no such batch."""
        return await get_voucher_batch_storage().update_matching(
            spec=QueryBuilder({"batch_id": str(batch_id)}),
            custom_update_set={"$set": VoucherBatchPartner().stored()},
        )

    @classmethod
    async def list_batches(cls) -> list[VoucherBatch]:
        """Every batch, the newest first."""
        return await get_voucher_batch_storage().list(sort=[("created_at", -1)])
