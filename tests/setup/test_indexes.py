"""The MongoDB indexes created at start-up."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pymongo.errors import DuplicateKeyError, OperationFailure

from application.setup import indexes


class TestIndexes:

    @pytest.mark.asyncio
    async def test_every_declared_index_is_created_idempotently_by_name(self):
        collections = {}

        class Database:
            def __getitem__(self, name):
                return collections.setdefault(name, MagicMock(create_index=AsyncMock()))

        with patch.object(indexes, "get_db_gateway", return_value=Database()):
            result = await indexes.ensure_indexes()

        assert result
        assert all(result.values())
        assert {i.name for i in indexes.INDEXES} == set(result)
        call = collections["users"].create_index.await_args_list[0]
        assert call.args == ([("telegram_id", 1)],)
        assert call.kwargs["name"] == "telegram_id_unique"
        assert call.kwargs["unique"] is True
        assert call.kwargs["partialFilterExpression"] == {"telegram_id": {"$gt": 0}, "is_active": True}

    @pytest.mark.asyncio
    async def test_an_index_that_cannot_be_built_is_reported_and_does_not_stop_the_others(self):
        failing = MagicMock(create_index=AsyncMock(side_effect=RuntimeError("E11000 duplicate key")))
        herald = MagicMock(send_server_event=AsyncMock())

        class Database:
            def __getitem__(self, name):
                return failing

        with patch.object(indexes, "get_db_gateway", return_value=Database()), \
                patch("adapters.telegram.alert.get_herald", return_value=herald):
            result = await indexes.ensure_indexes()
        assert result
        assert not any(result.values())
        assert herald.send_server_event.await_count == len(indexes.INDEXES)

    def test_the_indexes_the_grant_and_the_sweep_depend_on_are_declared(self):
        declared = {(i.collection, i.name): i for i in indexes.INDEXES}
        assert declared[("telegram_stars_payments", "charge_id_unique")].options == {"unique": True}
        assert declared[("telegram_stars_payments", "status_created")].keys == (("status", 1), ("created_ts", 1))
        webhook = declared[("adapty_processed_events", "webhook_unique")]
        assert webhook.keys == (("event_id", 1), ("user_id", 1), ("event_type", 1))
        assert webhook.options == {"unique": True}
        assert declared[("telegram_stars_payments", "subscription")].keys == (("telegram_id", 1), ("invoice_payload", 1))

    def test_voucher_keys_are_unique_by_key(self):
        declared = {(i.collection, i.name): i for i in indexes.INDEXES}
        key_unique = declared[("voucher_keys", "key_unique")]
        assert (key_unique.keys, key_unique.options) == ((("key", 1),), {"unique": True})
        assert declared[("voucher_keys", "batch_status")].keys == (("batch_id", 1), ("status", 1))
        assert declared[("voucher_batches", "batch_id_unique")].options == {"unique": True}

    def test_a_partner_entry_is_unique_by_transaction_and_kind(self):
        declared = {(i.collection, i.name): i for i in indexes.INDEXES}
        unique = declared[("partner_sales", "transaction_kind_unique")]
        assert (unique.keys, unique.options) == ((("transaction_id", 1), ("kind", 1)), {"unique": True})
        assert declared[("partner_sales", "occurred_ts")].keys == (("occurred_ts", 1),)
        payment = declared[("partner_sales", "account_payment_unique")]
        assert payment.keys == (("campaign_id", 1), ("user_id", 1), ("kind", 1), ("payment_number", 1))
        assert payment.options == {"unique": True, "partialFilterExpression": {"payment_number": {"$gt": 0}}}
        account = declared[("partner_accounts", "user_id_unique")]
        assert (account.keys, account.options) == ((("user_id", 1),), {"unique": True})
        assert declared[("referral_records", "referred_code_type")].keys == (("referred_id", 1), ("code_type", 1))

    @pytest.mark.asyncio
    async def test_the_old_deduplication_index_is_dropped_and_its_absence_is_fine(self):
        dedup = MagicMock(create_index=AsyncMock(), drop_index=AsyncMock())
        others = MagicMock(create_index=AsyncMock(), drop_index=AsyncMock())

        class Database:
            def __getitem__(self, name):
                return dedup if name == "adapty_processed_events" else others

        with patch.object(indexes, "get_db_gateway", return_value=Database()):
            await indexes.ensure_indexes()
            dedup.drop_index.assert_awaited_once_with("event_id_1_user_id_1")
            dedup.drop_index.side_effect = OperationFailure("index not found with name [event_id_1_user_id_1]", code=27)
            result = await indexes.ensure_indexes()
        assert result["webhook_unique"] is True

    def test_a_partner_is_unique_by_account_and_by_telegram_login_when_it_has_them(self):
        declared = {(i.collection, i.name): i for i in indexes.INDEXES}
        user = declared[("partners", "partner_user_unique")]
        assert user.keys == (("user_id", 1),)
        assert user.options == {"unique": True, "partialFilterExpression": {"user_id": {"$gt": ""}}}
        telegram = declared[("partners", "partner_telegram_id_unique")]
        assert telegram.keys == (("telegram_id", 1),)
        assert telegram.options == {"unique": True, "partialFilterExpression": {"telegram_id": {"$gt": 0}}}
        assert ("partners", "partner_telegram_unique") not in declared

    @pytest.mark.asyncio
    async def test_the_old_partner_telegram_index_is_dropped_by_name_not_by_its_keys(self):
        partners = MagicMock(create_index=AsyncMock(), drop_index=AsyncMock())
        others = MagicMock(create_index=AsyncMock(), drop_index=AsyncMock())

        class Database:
            def __getitem__(self, name):
                return partners if name == "partners" else others

        with patch.object(indexes, "get_db_gateway", return_value=Database()):
            result = await indexes.ensure_indexes()
        partners.drop_index.assert_awaited_once_with("partner_telegram_unique")
        assert result["partner_telegram_id_unique"] is True

    def test_referral_codes_are_unique_by_code(self):
        declared = {(i.collection, i.name): i for i in indexes.INDEXES}
        code_unique = declared[("referral_codes", "code_unique")]
        assert code_unique.keys == (("code", 1),)
        assert code_unique.options == {"unique": True}

    @pytest.mark.asyncio
    async def test_duplicates_that_stop_a_unique_index_are_reported_without_the_duplicated_value(self):
        duplicated = "SECRETCODE"
        failing = MagicMock(create_index=AsyncMock(side_effect=DuplicateKeyError(
            f'E11000 duplicate key error collection: referral_codes index: code_unique dup key: {{ code: "{duplicated}" }}',
            code=11000,
        )))
        herald = MagicMock(send_server_event=AsyncMock())

        class Database:
            def __getitem__(self, name):
                return failing

        with patch.object(indexes, "get_db_gateway", return_value=Database()), \
                patch("adapters.telegram.alert.get_herald", return_value=herald):
            result = await indexes.ensure_indexes()

        assert not result["code_unique"]
        sent = repr(herald.send_server_event.await_args_list)
        assert "duplicate" in sent
        assert duplicated not in sent
