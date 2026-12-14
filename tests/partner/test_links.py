"""
A partner's tracked links: one per placement, made in the cabinet. The site counts the visits of a link's page
(/r/<CODE>/<slug>); the customer bot records the accounts that enter the code through its Telegram button. Payments
are the code's: a link sees only the accounts it brought to the bot.
"""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest

from model.partner import (MAX_ACTIVE_LINKS, PartnerLink, PartnerLinkEntry, PartnerSale, PartnerSaleKind,
                           is_link_slug, link_counter_key, link_start_param, link_url, split_link_start_param)
from settings import Settings
from tests.partner.partners import CAMPAIGN, OTHER_CAMPAIGN, a_sale, account, entered_code, partner_database
from tests.partner.test_cabinet import cabinet
from tests.partner.test_display_name import CODE, a_code, a_partner
from tests.voucher.test_endpoints import user_token
from usecases.api.partner.exceptions import (InvalidLinkName, NoPartnerCode, PartnerLinkNotFound, PartnerNotBound,
                                             TooManyLinks)
from usecases.api.partner.links import (ArchivePartnerLinkUseCase, CreatePartnerLinkUseCase, ListPartnerLinksUseCase,
                                        PartnerLinkOfStartUseCase, RecordPartnerLinkClickUseCase,
                                        RecordPartnerLinkEntryUseCase)
from usecases.api.partner.models import (CreatePartnerLinkRequest, PartnerAccountRequest, PartnerLinkClickRequest,
                                         PartnerLinkRequest, PartnerLinkStartRequest, RecordPartnerLinkEntryRequest)

SITE = "https://example.com"
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def site():
    with patch("settings.Settings.TELEGRAM_SITE_URL", SITE):
        yield


def stored_links(database) -> list[PartnerLink]:
    return [PartnerLink.model_validate(doc) for doc in database[PartnerLink.identity()].docs]


def a_link(database, slug: str = "abcde", campaign_id: str = CAMPAIGN, archived: bool = False,
           clicks: int = 0, created_at: datetime = NOW) -> PartnerLink:
    link = PartnerLink(campaign_id=campaign_id, slug=slug, name=f"Video {slug}", clicks=clicks, created_at=created_at,
                       archived_at=NOW if archived else None)
    database[PartnerLink.identity()].docs.append(link.serialize())
    return link


def came_through(database, link: PartnerLink, paid: bool = False):
    """An account entered the code through ``link`` (and paid, when ``paid``)."""
    user_id = uuid4()
    entered_code(database, user_id, NOW, campaign_id=link.campaign_id)
    database[PartnerLinkEntry.identity()].docs.append(
        PartnerLinkEntry(link_id=link.uuid, campaign_id=link.campaign_id, user_id=user_id).serialize())
    if paid:
        database[PartnerSale.identity()].docs.append(a_sale(campaign_id=link.campaign_id, user_id=user_id).serialize())
    return user_id


def typed_the_code(database, paid: bool = False):
    """An account typed the code in the app: an entry of the campaign through no link."""
    user_id = uuid4()
    entered_code(database, user_id, NOW)
    if paid:
        database[PartnerSale.identity()].docs.append(a_sale(user_id=user_id).serialize())


async def links_of(user_id):
    return await ListPartnerLinksUseCase().execute(PartnerAccountRequest(user_id=user_id))


async def create(user_id, name: str = "YouTube video 12 Dec"):
    return await CreatePartnerLinkUseCase().execute(CreatePartnerLinkRequest(user_id=user_id, name=name))


async def click(code: str, slug: str) -> None:
    response = await RecordPartnerLinkClickUseCase().execute(PartnerLinkClickRequest(code=code, slug=slug))
    assert not response.has_errors() and response.value.model_dump() == {}


class TestLinkForm:

    def test_the_page_and_the_start_parameter_of_a_link(self):
        assert link_url(f"{SITE}/", CODE, "abcde") == f"{SITE}/r/{CODE}/abcde"
        assert link_start_param(CODE, "abcde") == f"{CODE}-abcde"

    @pytest.mark.parametrize("param,parts", [
        ("ANNA-abcde", ("ANNA", "abcde")),
        ("MY-CODE-abcde", ("MY-CODE", "abcde")),
        ("ANNA", None),
        ("-abcde", None),
        ("ANNA-abc", None),
        ("ANNA-ABCDE", None),
        ("ANNA-abcd0", None),  # 0 is not of the slug alphabet
    ])
    def test_a_start_parameter_splits_at_its_last_hyphen(self, param, parts):
        assert split_link_start_param(param) == parts

    def test_slugs_are_of_one_form_and_counter_keys_of_one_size(self):
        assert is_link_slug("k2m9p") and not is_link_slug("k2m9")
        assert len(link_counter_key("x" * 500, "y")) == 32
        assert link_counter_key("anna", "abcde") == link_counter_key("ANNA", "abcde")


@pytest.mark.asyncio
class TestCabinet:

    async def test_a_new_link_has_a_slug_a_page_and_a_start_parameter(self):
        with partner_database(indexed=True) as database:
            partner = a_partner(database)
            a_code(database)
            view = (await create(partner.user_id, "  YouTube   video 12 Dec ")).value
            (stored,) = stored_links(database)

        assert view.name == "YouTube video 12 Dec" and is_link_slug(view.slug) and view.slug == stored.slug
        assert view.url == f"{SITE}/r/{CODE}/{view.slug}" and view.start_param == f"{CODE}-{view.slug}"
        assert (view.clicks, view.entries, view.paying_accounts) == (0, 0, 0)
        assert stored.campaign_id == CAMPAIGN and stored.archived_at is None

    async def test_a_slug_the_campaign_has_is_not_used_again(self):
        with partner_database(indexed=True) as database:
            partner = a_partner(database)
            a_code(database)
            a_link(database, slug="aaaaa")
            with patch("usecases.api.partner.links.random_slug", side_effect=["aaaaa", "bbbbb"]):
                view = (await create(partner.user_id)).value

        assert view.slug == "bbbbb"

    @pytest.mark.parametrize("name", ["", "   ", "x" * 61])
    async def test_a_blank_or_long_name_is_refused(self, name):
        with partner_database() as database:
            partner = a_partner(database)
            a_code(database)
            response = await create(partner.user_id, name)
            assert isinstance(response.get_error(), InvalidLinkName) and not stored_links(database)

    async def test_the_most_active_links_are_a_limit_and_archived_ones_do_not_count(self):
        with partner_database() as database:
            partner = a_partner(database)
            a_code(database)
            for number in range(MAX_ACTIVE_LINKS):
                a_link(database, slug=f"{number:05d}")
            refused = await create(partner.user_id)
            database[PartnerLink.identity()].docs[0]["archived_at"] = NOW
            made = await create(partner.user_id)

        assert isinstance(refused.get_error(), TooManyLinks) and not made.has_errors()

    async def test_a_campaign_without_a_code_has_no_links(self):
        with partner_database() as database:
            partner = a_partner(database)
            assert isinstance((await create(partner.user_id)).get_error(), NoPartnerCode)

    async def test_an_account_that_is_no_partner_is_told_so(self):
        with partner_database() as database:
            user = account(database)
            assert isinstance((await links_of(user.uuid)).get_error(), PartnerNotBound)
            assert isinstance((await create(user.uuid)).get_error(), PartnerNotBound)

    async def test_each_link_counts_what_came_through_it_and_the_rest_is_the_codes(self):
        with partner_database() as database:
            partner = a_partner(database)
            a_code(database)
            older = a_link(database, slug="aaaaa", clicks=40, created_at=NOW - timedelta(days=2))
            newer = a_link(database, slug="bbbbb", clicks=7)
            removed = a_link(database, slug="ccccc", archived=True)
            came_through(database, older, paid=True)
            came_through(database, older)
            came_through(database, newer)
            came_through(database, removed, paid=True)
            typed_the_code(database, paid=True)
            typed_the_code(database)
            other = a_link(database, slug="ddddd", campaign_id=OTHER_CAMPAIGN)
            came_through(database, other, paid=True)
            answer = (await links_of(partner.user_id)).value

        assert [link.slug for link in answer.links] == ["bbbbb", "aaaaa"]
        assert [(link.clicks, link.entries, link.paying_accounts) for link in answer.links] == [(7, 1, 0), (40, 2, 1)]
        assert answer.links[1].url == f"{SITE}/r/{CODE}/aaaaa"
        # 6 accounts entered the code, 3 paid; 4 and 2 of them came through a link, the archived one included.
        assert (answer.unattributed.entries, answer.unattributed.paying_accounts) == (2, 1)
        assert answer.max_links == MAX_ACTIVE_LINKS

    async def test_a_refunded_payment_still_makes_a_paying_account(self):
        with partner_database() as database:
            partner = a_partner(database)
            a_code(database)
            link = a_link(database)
            user_id = came_through(database, link, paid=True)
            database[PartnerSale.identity()].docs.append(a_sale(user_id=user_id, kind=PartnerSaleKind.REFUND,
                                                                share_usd=Decimal("-1")).serialize())
            (view,) = (await links_of(partner.user_id)).value.links

        assert view.paying_accounts == 1

    async def test_an_archived_link_leaves_the_list_and_cannot_be_archived_again(self):
        with partner_database() as database:
            partner = a_partner(database)
            a_code(database)
            a_link(database)
            archived = await ArchivePartnerLinkUseCase().execute(PartnerLinkRequest(user_id=partner.user_id,
                                                                                    slug="abcde"))
            again = await ArchivePartnerLinkUseCase().execute(PartnerLinkRequest(user_id=partner.user_id,
                                                                                 slug="abcde"))
            listed = (await links_of(partner.user_id)).value.links

        assert archived.value.slug == "abcde" and isinstance(again.get_error(), PartnerLinkNotFound)
        assert listed == []

    async def test_another_partners_link_cannot_be_archived(self):
        with partner_database() as database:
            partner = a_partner(database)
            a_link(database, campaign_id=OTHER_CAMPAIGN)
            response = await ArchivePartnerLinkUseCase().execute(PartnerLinkRequest(user_id=partner.user_id,
                                                                                    slug="abcde"))
            (link,) = stored_links(database)

        assert isinstance(response.get_error(), PartnerLinkNotFound) and link.archived_at is None


@pytest.mark.asyncio
class TestClicks:

    async def test_a_visit_counts_on_the_active_link_of_the_code(self):
        with partner_database() as database:
            a_partner(database)
            a_code(database)
            a_link(database)
            await click(CODE.lower(), "abcde")
            await click(CODE, "abcde")
            (link,) = stored_links(database)

        assert link.clicks == 2

    async def test_every_other_visit_gets_the_same_answer_and_counts_nothing(self):
        with partner_database() as database:
            a_partner(database)
            a_code(database)
            a_link(database, slug="aaaaa", archived=True)
            a_link(database, slug="bbbbb", campaign_id=OTHER_CAMPAIGN)
            a_code(database, "BORIS", campaign_id=OTHER_CAMPAIGN)
            for code, slug in [(CODE, "aaaaa"), (CODE, "bbbbb"), (CODE, "zzzzz"), ("NOSUCH", "aaaaa"),
                               (CODE, "AAAAA"), ("no code", "x")]:
                await click(code, slug)
            clicks = [link.clicks for link in stored_links(database)]

        assert clicks == [0, 0]


@pytest.mark.asyncio
class TestBotStart:

    async def test_a_links_start_parameter_names_its_code_and_link(self):
        with partner_database() as database:
            a_partner(database)
            a_code(database)
            link = a_link(database)
            found = (await PartnerLinkOfStartUseCase().execute(PartnerLinkStartRequest(
                start_param=f"{CODE.lower()}-abcde"))).value

        assert (found.code, found.campaign_id, found.link_id) == (CODE.lower(), CAMPAIGN, link.uuid)

    @pytest.mark.parametrize("param", [CODE, f"{CODE}-zzzzz", f"{CODE}-aaaaa", "NOSUCH-abcde", "PROMO-abcde"])
    async def test_any_other_parameter_is_no_link(self, param):
        with partner_database() as database:
            a_partner(database)
            a_code(database)
            a_code(database, "PROMO", campaign_id="spring_sale")
            a_link(database)
            a_link(database, slug="aaaaa", archived=True)
            response = await PartnerLinkOfStartUseCase().execute(PartnerLinkStartRequest(start_param=param))

        assert isinstance(response.get_error(), PartnerLinkNotFound)

    async def test_an_account_is_recorded_once_per_campaign(self):
        with partner_database(indexed=True) as database:
            first, second = a_link(database, slug="aaaaa"), a_link(database, slug="bbbbb")
            user_id = uuid4()
            answers = [(await RecordPartnerLinkEntryUseCase().execute(RecordPartnerLinkEntryRequest(
                link_id=link.uuid, campaign_id=CAMPAIGN, user_id=user_id))).value.recorded
                for link in (first, second)]
            entries = database[PartnerLinkEntry.identity()].docs

        assert answers == [True, False] and len(entries) == 1 and entries[0]["link_id"] == str(first.uuid)


class TestEndpoints:

    def test_the_cabinets_links_from_making_to_removing(self):
        with cabinet() as (client, database):
            partner = a_partner(database)
            a_code(database)
            headers = user_token(partner.user_id)
            made = client.post("/v1/partner/links", json={"name": "YouTube video 12 Dec"}, headers=headers)
            slug = made.json()["data"]["slug"]
            clicked = client.post(f"/v1/partner/public/{CODE}/links/{slug}/click")
            listed = client.get("/v1/partner/links", headers=headers)
            bad_name = client.post("/v1/partner/links", json={"name": " "}, headers=headers)
            removed = client.delete(f"/v1/partner/links/{slug}", headers=headers)
            unknown = client.delete(f"/v1/partner/links/{slug}", headers=headers)

        assert made.status_code == 200 and set(made.json()["data"]) == {
            "slug", "name", "url", "start_param", "created_at", "clicks", "entries", "paying_accounts"}
        assert clicked.status_code == 200
        data = listed.json()["data"]
        assert data["links"][0]["clicks"] == 1 and data["links"][0]["url"] == f"{SITE}/r/{CODE}/{slug}"
        assert data["unattributed"] == {"entries": 0, "paying_accounts": 0} and data["max_links"] == MAX_ACTIVE_LINKS
        assert bad_name.status_code == 422 and bad_name.json()["errors"][0]["code"] == InvalidLinkName.code
        assert removed.status_code == 200 and removed.json()["data"]["slug"] == slug
        assert unknown.status_code == 404 and unknown.json()["errors"][0]["code"] == PartnerLinkNotFound.code

    @pytest.mark.parametrize("method,path", [("get", "/v1/partner/links"), ("post", "/v1/partner/links"),
                                             ("delete", "/v1/partner/links/abcde")])
    def test_the_cabinets_routes_need_a_user_token(self, method, path):
        with cabinet() as (client, _):
            assert client.request(method.upper(), path, json={"name": "x"}).status_code in (401, 403)

    def test_a_click_is_answered_the_same_for_any_code_and_link(self):
        with cabinet() as (client, database):
            a_partner(database)
            a_code(database)
            a_link(database)
            answers = [client.post(f"/v1/partner/public/{code}/links/{slug}/click")
                       for code, slug in [(CODE, "abcde"), (CODE, "zzzzz"), ("NOSUCH", "abcde"), ("x", "y")]]

        assert {answer.status_code for answer in answers} == {200}
        assert len({answer.content for answer in answers}) == 1

    def test_a_link_counts_at_most_its_cap_and_is_still_answered(self):
        with cabinet() as (client, database), patch.object(Settings, "RATE_LIMIT_PARTNER_CLICK_REQUESTS", 100), \
                patch("sdk.security.rate_limiter.partner_link_click_cap.requests", 3):
            a_partner(database)
            a_code(database)
            a_link(database)
            statuses = [client.post(f"/v1/partner/public/{CODE}/links/abcde/click").status_code for _ in range(5)]
            (link,) = stored_links(database)

        assert statuses == [200] * 5 and link.clicks == 3

    def test_clicks_are_limited_per_client_address(self):
        with cabinet() as (client, _), patch("sdk.security.rate_limiter.partner_click_rate_limiter.requests", 2):
            statuses = [client.post("/v1/partner/public/NOSUCH/links/abcde/click").status_code for _ in range(3)]

        assert statuses == [200, 200, 429]
