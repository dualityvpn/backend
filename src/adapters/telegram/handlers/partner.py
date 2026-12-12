"""
Partners from the operator bot: /partner_stats counts what each partner campaign brought and its share;
/partner_invite makes the link that binds a campaign to its partner's Telegram account; /payouts, /payout_paid and
/payout_reject handle the partners' payout requests.
"""
from uuid import UUID

from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from usecases.api.admin.partners.invite import CreatePartnerInviteUseCase
from usecases.api.admin.partners.payouts import (MarkPartnerPayoutPaidUseCase, OpenPartnerPayoutsUseCase,
                                                 RejectPartnerPayoutUseCase)
from usecases.api.admin.partners.stats import PartnerStatsUseCase
from usecases.api.partner.models import (CreatePartnerInviteRequest, MarkPayoutPaidRequest, OpenPayoutsRequest,
                                         PartnerStatsRequest, RejectPayoutRequest)

from .base import create_router
from ..formatters.partner import PartnerFormatter

router = create_router()


def operator_of(message: Message) -> str:
    return message.from_user.username or str(message.from_user.id)


def payout_id_of(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


@router.message(Command("partner_stats"))
async def cmd_partner_stats(message: Message, command: CommandObject) -> None:
    """/partner_stats [YYYY-MM]: per campaign, the month's sales and the partner's share; else the last full month."""
    month: str = (command.args or "").strip()
    try:
        request = PartnerStatsRequest.of_month(month) if month else PartnerStatsRequest()
    except ValueError:
        await message.answer(PartnerFormatter.USAGE)
        return
    response = await PartnerStatsUseCase().execute(request)
    if response.has_errors():
        await message.answer(f"Unable to count partner sales: {type(response.get_error()).__name__}")
        return
    for text in PartnerFormatter.stats(response.value):
        await message.answer(text, parse_mode="HTML")


@router.message(Command("partner_invite"))
async def cmd_partner_invite(message: Message, command: CommandObject) -> None:
    """/partner_invite <campaign>: a one-time customer bot link that binds the campaign to whoever opens it."""
    arguments = (command.args or "").split()
    if len(arguments) != 1:
        await message.answer(PartnerFormatter.INVITE_USAGE)
        return
    response = await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(
        campaign_id=arguments[0], operator=operator_of(message)))
    if response.has_errors():
        await message.answer(f"No invite: {response.get_error().message}")
        return
    await message.answer(PartnerFormatter.invite(response.value), parse_mode="HTML")


@router.message(Command("payouts"))
async def cmd_payouts(message: Message) -> None:
    """/payouts: the open payout requests, oldest first, overdue ones flagged."""
    response = await OpenPartnerPayoutsUseCase().execute(OpenPayoutsRequest())
    if response.has_errors():
        await message.answer(f"Unable to list payouts: {type(response.get_error()).__name__}")
        return
    for text in PartnerFormatter.payouts(response.value):
        await message.answer(text, parse_mode="HTML")


@router.message(Command("payout_paid"))
async def cmd_payout_paid(message: Message, command: CommandObject) -> None:
    """/payout_paid <request_id> <tx_hash>: the request was paid by that Polygon transaction."""
    arguments = (command.args or "").split()
    payout_id = payout_id_of(arguments[0]) if len(arguments) == 2 else None
    if payout_id is None:
        await message.answer(PartnerFormatter.PAID_USAGE)
        return
    response = await MarkPartnerPayoutPaidUseCase().execute(MarkPayoutPaidRequest(
        payout_id=payout_id, tx_hash=arguments[1], operator=operator_of(message)))
    if response.has_errors():
        await message.answer(f"Not marked paid: {response.get_error().message}")
        return
    await message.answer(PartnerFormatter.decided(response.value), parse_mode="HTML")


@router.message(Command("payout_reject"))
async def cmd_payout_reject(message: Message, command: CommandObject) -> None:
    """/payout_reject <request_id> <reason>: the request is rejected; the partner reads the reason."""
    arguments = (command.args or "").split(maxsplit=1)
    payout_id = payout_id_of(arguments[0]) if len(arguments) == 2 else None
    if payout_id is None or not arguments[1].strip():
        await message.answer(PartnerFormatter.REJECT_USAGE)
        return
    response = await RejectPartnerPayoutUseCase().execute(RejectPayoutRequest(
        payout_id=payout_id, reason=arguments[1], operator=operator_of(message)))
    if response.has_errors():
        await message.answer(f"Not rejected: {response.get_error().message}")
        return
    await message.answer(PartnerFormatter.decided(response.value), parse_mode="HTML")
