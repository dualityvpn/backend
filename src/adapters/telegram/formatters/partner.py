"""Formatters of the partner commands of the operator bot."""
from datetime import timedelta
from decimal import Decimal
from html import escape

from model.partner import PayoutStatus
from usecases.api.partner.models import (CampaignStats, CreatePartnerInviteResponse, DecidedPayoutResponse,
                                         OpenPayout, OpenPayoutsResponse, PartnerStatsResponse)

from .messages import in_messages


class PartnerFormatter:
    """Texts of /partner_stats (counts, amounts and the payout wallet per campaign, no account of anyone), of
    /partner_invite and of the payout commands."""

    USAGE = "Usage: /partner_stats [YYYY-MM] (the last full month without it)"
    INVITE_USAGE = "Usage: /partner_invite <campaign>"
    PAID_USAGE = "Usage: /payout_paid <request id> <Polygon transaction id, 0x...>"
    REJECT_USAGE = "Usage: /payout_reject <request id> <reason, shown to the partner>"

    @classmethod
    def usd(cls, amount: Decimal | float) -> str:
        return f"{amount:.2f} USD"

    @classmethod
    def code(cls, text: str) -> str:
        return f"<code>{escape(text)}</code>"

    @classmethod
    def campaign(cls, campaign: CampaignStats) -> str:
        payout = "due" if campaign.payout_due else "below minimum"
        wallet = f"wallet {cls.code(campaign.payout_wallet)}" if campaign.payout_wallet else "no wallet"
        return (
            f"{cls.code(campaign.campaign_id)}: {campaign.accounts_entered} entered, "
            f"{campaign.paying_accounts} paying, {campaign.sales} sales, {campaign.refunds} refunds, "
            f"net {cls.usd(campaign.net_revenue_usd)}, share {cls.usd(campaign.share_usd)}, "
            f"payable {cls.usd(campaign.payable_usd)} ({payout}), {wallet}"
        )

    @classmethod
    def stats(cls, report: PartnerStatsResponse) -> list[str]:
        """The report, as messages of whole lines within Telegram's limit."""
        last_day = report.end - timedelta(days=1)
        lines = [
            f"<b>Partner sales</b> {report.start:%Y-%m-%d} to {last_day:%Y-%m-%d}, "
            f"share {report.full_share_percent:g}% of an account's first {report.full_share_payments} payments, "
            f"{report.later_share_percent:g}% of later ones, payable: entries before "
            f"{report.payable_before:%Y-%m-%d}, minimum payout {cls.usd(report.minimum_payout_usd)}"
        ]
        lines += [cls.campaign(campaign) for campaign in report.campaigns] or ["No partner code entries or sales"]
        return in_messages(lines)

    @classmethod
    def invite(cls, response: CreatePartnerInviteResponse) -> str:
        return (f"Invite of {cls.code(response.campaign_id)}, for one use until {response.expires_at:%Y-%m-%d %H:%M} "
                f"UTC. Send it to the partner only: whoever opens it becomes the partner.\n{escape(response.link)}")

    @classmethod
    def open_payout(cls, open_payout: OpenPayout) -> str:
        payout = open_payout.payout
        due = f"OVERDUE since {open_payout.due_by:%Y-%m-%d}" if open_payout.overdue else \
            f"due by {open_payout.due_by:%Y-%m-%d}"
        flags = "".join(f", CHECK {flag.value}" for flag in open_payout.flags)
        return (f"{cls.code(str(payout.uuid))}: {cls.code(payout.campaign_id)} {cls.usd(payout.amount_usd)} to "
                f"{cls.code(payout.wallet)}, requested {payout.requested_at:%Y-%m-%d}, {due}{flags}")

    @classmethod
    def payouts(cls, response: OpenPayoutsResponse) -> list[str]:
        overdue = sum(1 for payout in response.payouts if payout.overdue)
        lines = [f"<b>Open payout requests</b>: {len(response.payouts)}, {overdue} overdue "
                 f"(paid within {response.payout_within_days} days)"]
        lines += [cls.open_payout(payout) for payout in response.payouts] or ["None"]
        return in_messages(lines)

    @classmethod
    def decided(cls, response: DecidedPayoutResponse) -> str:
        payout = response.payout
        if payout.status == PayoutStatus.PAID:
            done = f"paid by {cls.code(payout.tx_hash)}"
        else:
            done = f"rejected: {escape(payout.reason or '')}"
        told = "the partner was told" if response.partner_notified else "the partner was NOT told (tell them)"
        return (f"Payout {cls.code(str(payout.uuid))} of {cls.code(payout.campaign_id)}, "
                f"{cls.usd(payout.amount_usd)} to {cls.code(payout.wallet)}, {done}; {told}")
