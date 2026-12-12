"""Voucher batches from the operator bot: /voucher_batch makes one and sends its keys as a file, /voucher_stats counts."""
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message

from usecases.api.admin.vouchers.create_batch import CreateVoucherBatchUseCase
from usecases.api.admin.vouchers.list_batches import ListVoucherBatchesUseCase
from usecases.api.voucher.models import CreateVoucherBatchRequest, ListVoucherBatchesRequest
from usecases.api.voucher.products import voucher_product_ids

from .base import create_router
from ..formatters.voucher import VoucherFormatter

router = create_router()


@router.message(Command("voucher_batch"))
async def cmd_voucher_batch(message: Message, command: CommandObject) -> None:
    """
    /voucher_batch <product> <count> <reseller> <wholesale_usd>: the keys come back as a document, never as text.
    ``wholesale_usd`` is what the reseller pays for one key, in USD.
    """
    arguments: list[str] = (command.args or "").split()
    if len(arguments) != 4 or not arguments[1].isdigit():
        await message.answer(VoucherFormatter.batch_usage(voucher_product_ids()))
        return
    product_id, count, reseller, wholesale_price = arguments[0], int(arguments[1]), arguments[2], arguments[3]
    try:
        request = CreateVoucherBatchRequest(product_id=product_id, count=count, reseller=reseller,
                                            wholesale_price=wholesale_price)
    except ValueError:
        await message.answer(VoucherFormatter.BATCH_BOUNDS)
        return
    response = await CreateVoucherBatchUseCase().execute(request)
    if response.has_errors():
        await message.answer(f"Not created: {response.get_error().message}\n"
                             f"{VoucherFormatter.batch_usage(voucher_product_ids())}")
        return
    batch = response.value
    await message.answer_document(
        BufferedInputFile(VoucherFormatter.batch_file(batch), filename=VoucherFormatter.batch_file_name(batch)),
        caption=VoucherFormatter.batch_caption(batch),
        parse_mode="HTML",
    )


@router.message(Command("voucher_stats"))
async def cmd_voucher_stats(message: Message) -> None:
    """/voucher_stats: every batch with its active, redeemed and revoked counts."""
    response = await ListVoucherBatchesUseCase().execute(ListVoucherBatchesRequest())
    if response.has_errors():
        await message.answer(f"Unable to count vouchers: {type(response.get_error()).__name__}")
        return
    for text in VoucherFormatter.stats(response.value.batches):
        await message.answer(text, parse_mode="HTML")
