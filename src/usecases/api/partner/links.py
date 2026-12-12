"""
Use cases: a partner's tracked links (docs/PARTNERS.md, "Tracked links"). The partner makes a link per placement in
the cabinet; the site counts the visits of its page; the customer bot records the accounts that enter the code
through its page's Telegram button. Payments are the code's (the campaign's); a link only sees the accounts it
brought to the bot.
"""
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from duality_config.catalog import InstalledConfig
from pymongo.errors import DuplicateKeyError

from model.partner import (LINK_SLUG_ATTEMPTS, MAX_ACTIVE_LINKS, LinkNameNotValid, Partner, PartnerLink,
                           PartnerLinkEntry, PartnerSaleKind, is_link_slug, link_start_param, link_url,
                           normalized_link_name, random_slug, split_link_start_param)
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.referral.exceptions import UniqueCodeGenerationFailed
from usecases.storage.shortcuts import get_partner_link_entry_storage, get_partner_link_storage

from .base import BasePartnerUseCase
from .counting import campaign_stats, payable_before
from .exceptions import InvalidLinkName, NoPartnerCode, PartnerLinkNotFound, TooManyLinks
from .models import (ArchivePartnerLinkResponse, CreatePartnerLinkRequest, PartnerAccountRequest,
                     PartnerLinkClickRequest, PartnerLinkClickResponse, PartnerLinkRequest, PartnerLinksResponse,
                     PartnerLinkStartRequest, PartnerLinkStartResponse, PartnerLinkView, RecordPartnerLinkEntryRequest,
                     RecordPartnerLinkEntryResponse, UnattributedCounts)


class BasePartnerLinkUseCase(BasePartnerUseCase):
    """The reads and writes of the links and of the accounts that came through them."""

    @classmethod
    def active_link_spec(cls, campaign_id: str, slug: str) -> AndQueryUnit:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"campaign_id": campaign_id}))
        spec.add(QueryBuilder({"slug": slug}))
        spec.add(QueryBuilder({"archived_at": None}))
        return spec

    @classmethod
    async def links_of(cls, campaign_id: str) -> list[PartnerLink]:
        """Every link of the campaign, archived ones included, newest first."""
        links = await get_partner_link_storage().list(spec=QueryBuilder({"campaign_id": campaign_id}))
        return sorted(links, key=lambda link: link.created_at, reverse=True)

    @classmethod
    async def find_active_link(cls, campaign_id: str, slug: str) -> PartnerLink | None:
        return await get_partner_link_storage().get_single(spec=cls.active_link_spec(campaign_id, slug))

    @classmethod
    async def link_entries_of(cls, campaign_id: str) -> list[PartnerLinkEntry]:
        return await get_partner_link_entry_storage().list(spec=QueryBuilder({"campaign_id": campaign_id}))

    @classmethod
    async def campaign_code_of(cls, partner: Partner) -> str:
        """The code a link's page and start parameter carry. NoPartnerCode for a campaign without one."""
        code = await cls.campaign_code(partner.campaign_id)
        if code is None:
            raise NoPartnerCode()
        return code

    @classmethod
    def view_of(cls, link: PartnerLink, code: str, entries: int = 0, paying_accounts: int = 0) -> PartnerLinkView:
        return PartnerLinkView(slug=link.slug, name=link.name, url=link_url(str(Settings.TELEGRAM_SITE_URL), code,
                                                                            link.slug),
                               start_param=link_start_param(code, link.slug), created_at=link.created_at,
                               clicks=link.clicks, entries=entries, paying_accounts=paying_accounts)


class ListPartnerLinksUseCase(BasePartnerLinkUseCase):
    """
    The partner's active links, newest first, each with its clicks, the accounts that entered the code through it
    and how many of them paid; and what came by the code through no link (all the links, archived ones included, are
    taken off the campaign's counts).
    """

    async def __execute__(
            self: Self,
            request: PartnerAccountRequest,
    ) -> BaseUseCaseResponse[PartnerLinksResponse]:
        partner = await self.partner_of(request.user_id)
        campaign_id = partner.campaign_id
        links = await self.links_of(campaign_id)
        code = await self.campaign_code(campaign_id)
        terms = InstalledConfig.partners()
        sales = await self.sales_of_campaign(campaign_id)
        stats = campaign_stats(campaign_id, await self.promo_entries_of_campaign(campaign_id), sales, terms,
                               payable_before(datetime.now(UTC), terms.payout_delay_days), partner.payout_wallet)
        # The accounts counted as paying by the campaign's counts: those with a numbered sale.
        paying = {sale.user_id for sale in sales
                  if sale.payment_number is not None and sale.kind == PartnerSaleKind.SALE}
        accounts_by_link: dict[UUID, set[UUID]] = {}
        for entry in await self.link_entries_of(campaign_id):
            accounts_by_link.setdefault(entry.link_id, set()).add(entry.user_id)
        all_entered = set().union(*accounts_by_link.values()) if accounts_by_link else set()
        views = [self.view_of(link, code, entries=len(accounts_by_link.get(link.uuid, set())),
                              paying_accounts=len(accounts_by_link.get(link.uuid, set()) & paying))
                 for link in links if link.archived_at is None and code is not None]
        unattributed = UnattributedCounts(entries=max(stats.accounts_entered - len(all_entered), 0),
                                          paying_accounts=max(stats.paying_accounts - len(all_entered & paying), 0))
        return BaseUseCaseResponse(PartnerLinksResponse(links=views, unattributed=unattributed,
                                                        max_links=MAX_ACTIVE_LINKS))


class CreatePartnerLinkUseCase(BasePartnerLinkUseCase):
    """
    A new link of the partner's campaign, with a slug of its own. Refused for a name that is blank or too long, for a
    partner with MAX_ACTIVE_LINKS active links and for a campaign without a code.
    """

    async def __execute__(
            self: Self,
            request: CreatePartnerLinkRequest,
    ) -> BaseUseCaseResponse[PartnerLinkView]:
        partner = await self.partner_of(request.user_id)
        try:
            name = normalized_link_name(request.name)
        except LinkNameNotValid:
            raise InvalidLinkName()
        code = await self.campaign_code_of(partner)
        active = AndQueryUnit()
        active.add(QueryBuilder({"campaign_id": partner.campaign_id}))
        active.add(QueryBuilder({"archived_at": None}))
        if await get_partner_link_storage().count(spec=active) >= MAX_ACTIVE_LINKS:
            raise TooManyLinks()
        for _ in range(LINK_SLUG_ATTEMPTS):
            link = PartnerLink(campaign_id=partner.campaign_id, slug=random_slug(), name=name)
            try:
                await get_partner_link_storage().create(link)
            except DuplicateKeyError:
                continue  # the slug is the campaign's already (partner_link_slug_unique)
            return BaseUseCaseResponse(self.view_of(link, code))
        raise UniqueCodeGenerationFailed()


class ArchivePartnerLinkUseCase(BasePartnerLinkUseCase):
    """
    The partner removes a link from the cabinet: it is archived, its page counts no more clicks and its start
    parameter enters the code as a link no more. What came through it stays off the unattributed counts.
    """

    async def __execute__(
            self: Self,
            request: PartnerLinkRequest,
    ) -> BaseUseCaseResponse[ArchivePartnerLinkResponse]:
        partner = await self.partner_of(request.user_id)
        archived_at = datetime.now(UTC)
        archived = await get_partner_link_storage().update_matching(
            spec=self.active_link_spec(partner.campaign_id, request.slug),
            custom_update_set={"$set": {"archived_at": archived_at}})
        if archived is None:
            raise PartnerLinkNotFound()
        return BaseUseCaseResponse(ArchivePartnerLinkResponse(slug=archived.slug, archived_at=archived_at))


class RecordPartnerLinkClickUseCase(BasePartnerLinkUseCase):
    """
    A visit of a link page, reported by the site: one more click of the active link of the code's campaign. Nothing of
    the visitor is stored. Every request gets the same empty answer, counted or not.
    """

    async def __execute__(
            self: Self,
            request: PartnerLinkClickRequest,
    ) -> BaseUseCaseResponse[PartnerLinkClickResponse]:
        partner = await self.partner_of_code(request.code)
        if partner is not None and is_link_slug(request.slug):
            await get_partner_link_storage().update_matching(
                spec=self.active_link_spec(partner.campaign_id, request.slug),
                custom_update_set={"$inc": {"clicks": 1}})
        return BaseUseCaseResponse(PartnerLinkClickResponse())


class PartnerLinkOfStartUseCase(BasePartnerLinkUseCase):
    """
    The link a customer bot start parameter ``<CODE>-<slug>`` names: the code, its campaign and the active link with
    the slug. PartnerLinkNotFound for any other parameter (a code, a code with a hyphen, an archived or unknown
    link): the bot then takes the parameter as it always has.
    """

    async def __execute__(
            self: Self,
            request: PartnerLinkStartRequest,
    ) -> BaseUseCaseResponse[PartnerLinkStartResponse]:
        parts = split_link_start_param(request.start_param)
        if parts is None:
            raise PartnerLinkNotFound()
        code, slug = parts
        partner = await self.partner_of_code(code)
        link = await self.find_active_link(partner.campaign_id, slug) if partner else None
        if link is None:
            raise PartnerLinkNotFound()
        return BaseUseCaseResponse(PartnerLinkStartResponse(code=code, campaign_id=link.campaign_id,
                                                            link_id=link.uuid))


class RecordPartnerLinkEntryUseCase(BasePartnerLinkUseCase):
    """
    The account entered the campaign's code through the link: recorded once per account and campaign (the unique
    index partner_link_entry_unique), the first link it came through.
    """

    async def __execute__(
            self: Self,
            request: RecordPartnerLinkEntryRequest,
    ) -> BaseUseCaseResponse[RecordPartnerLinkEntryResponse]:
        entry = PartnerLinkEntry(link_id=request.link_id, campaign_id=request.campaign_id, user_id=request.user_id)
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"campaign_id": request.campaign_id}))
        spec.add(QueryBuilder({"user_id": str(request.user_id)}))
        if await get_partner_link_entry_storage().get_single(spec=spec) is not None:
            return BaseUseCaseResponse(RecordPartnerLinkEntryResponse(recorded=False))
        try:
            await get_partner_link_entry_storage().create(entry)
        except DuplicateKeyError:
            return BaseUseCaseResponse(RecordPartnerLinkEntryResponse(recorded=False))
        return BaseUseCaseResponse(RecordPartnerLinkEntryResponse(recorded=True))
