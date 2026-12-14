"""The operator bot's voucher commands: keys only in a document, never in a message or a log line."""
import logging
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.filters import CommandObject

from adapters.telegram.handlers import voucher as voucher_handlers
from adapters.telegram.handlers.base import UsernameWhitelist
from model.voucher import normalized_voucher_key
from tests.fakes.catalog import BASIC_YEAR, SMALL_PACKAGE
from tests.voucher.vouchers import stored_keys, voucher_database


def operator_message() -> MagicMock:
    return MagicMock(answer=AsyncMock(), answer_document=AsyncMock())


def sent_texts(message: MagicMock) -> str:
    return repr(message.answer.await_args_list) + repr(message.answer_document.await_args_list[0].kwargs
                                                       if message.answer_document.await_args_list else "")


@pytest.mark.asyncio
async def test_a_batch_comes_back_as_a_file_of_its_keys(caplog):
    message = operator_message()
    with voucher_database() as database, caplog.at_level(logging.DEBUG):
        await voucher_handlers.cmd_voucher_batch(message, CommandObject(args=f"{BASIC_YEAR.id} 3 shop-1 4.50"))

    message.answer.assert_not_awaited()
    (document,), sent = message.answer_document.await_args
    lines = document.data.decode("utf-8").split()
    assert sorted(normalized_voucher_key(line) for line in lines) == sorted(v.key for v in stored_keys(database))
    assert document.filename.endswith(".txt")
    assert "at 4.50 USD a key" in sent["caption"]
    assert {(v.wholesale_price, v.wholesale_currency) for v in stored_keys(database)} == {(Decimal("4.50"), "USD")}
    for line in lines:
        assert line not in sent["caption"]
        assert line not in caplog.text
        assert normalized_voucher_key(line) not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [None, "", BASIC_YEAR.id, f"{BASIC_YEAR.id} many shop-1 4.50", f"{BASIC_YEAR.id} 3",
                                  f"{BASIC_YEAR.id} 3 shop-1"])
async def test_a_command_without_its_four_arguments_gets_the_usage_with_the_products(args):
    message = operator_message()
    with voucher_database() as database:
        await voucher_handlers.cmd_voucher_batch(message, CommandObject(args=args))

    (text,), _ = message.answer.await_args
    assert text.startswith("Usage: /voucher_batch") and BASIC_YEAR.id in text
    assert stored_keys(database) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [f"{SMALL_PACKAGE.id} 3 shop-1 4.50", f"{BASIC_YEAR.id} 5000 shop-1 4.50",
                                  f"{BASIC_YEAR.id} 3 ivan@example.com 4.50", f"{BASIC_YEAR.id} 3 shop-1 0",
                                  f"{BASIC_YEAR.id} 3 shop-1 4,50", f"{BASIC_YEAR.id} 3 shop-1 4.505"])
async def test_a_batch_that_cannot_be_made_is_refused_with_nothing_stored(args):
    message = operator_message()
    with voucher_database() as database:
        await voucher_handlers.cmd_voucher_batch(message, CommandObject(args=args))

    message.answer.assert_awaited_once()
    message.answer_document.assert_not_awaited()
    assert stored_keys(database) == []


@pytest.mark.asyncio
async def test_stats_count_the_batches_without_a_key():
    message = operator_message()
    with voucher_database() as database:
        await voucher_handlers.cmd_voucher_batch(operator_message(),
                                                 CommandObject(args=f"{BASIC_YEAR.id} 2 shop-1 4.5"))
        await voucher_handlers.cmd_voucher_stats(message)
        keys = [voucher.key for voucher in stored_keys(database)]

    text = sent_texts(message)
    assert "shop-1" in text and "2 / 0 / 0 of 2 at 4.50 USD" in text
    assert not any(key in text for key in keys)


@pytest.mark.asyncio
async def test_the_voucher_commands_answer_only_the_super_users():
    (whitelist,) = [f.callback for f in voucher_handlers.router.message._handler.filters]
    assert isinstance(whitelist, UsernameWhitelist)
    stranger = MagicMock()
    stranger.from_user.username = "stranger"
    assert await whitelist(stranger) is False
