"""
The Partner Terms: a new partner accepts the catalogue's current version to get a code, an existing one accepts a
newer version later, and every acceptance is kept (version, when, where from).
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from duality_config.catalog import InstalledConfig

from model.partner import USER_AGENT_MAX_LENGTH, Partner, TermsChannel
from tests.partner.partners import (CAMPAIGN, accepted_terms, account, partner_database, partner_terms,
                                   stored_acceptances, stored_partners)
from tests.partner.test_cabinet import cabinet
from tests.voucher.test_endpoints import user_token
from usecases.api.partner import signup as signup_module
from usecases.api.partner.exceptions import PartnerNotBound, PartnerTermsNotAccepted
from usecases.api.partner.models import (AcceptPartnerTermsRequest, PartnerAccountRequest, PartnerTermsConsent,
                                         SignUpPartnerRequest)
from usecases.api.partner.overview import PartnerOverviewUseCase
from usecases.api.partner.signup import SignUpPartnerUseCase
from usecases.api.partner.terms import AcceptPartnerTermsUseCase

PAST = datetime(2026, 3, 10, tzinfo=UTC)
NEWER = "9.9"


@pytest.fixture(autouse=True)
def quiet():
    with patch.object(signup_module, "alert", AsyncMock()), patch("settings.Settings.TELEGRAM_SITE_URL",
                                                                  "https://example.com"):
        yield


def current() -> str:
    return InstalledConfig.partners().terms_version


def a_version(version: str) -> PartnerTermsConsent:
    return PartnerTermsConsent(version=version, channel=TermsChannel.WEB)


async def sign_up(user_id, terms: PartnerTermsConsent | None):
    return await SignUpPartnerUseCase().execute(SignUpPartnerRequest(user_id=user_id, terms=terms))


async def accept(user_id, terms: PartnerTermsConsent):
    return await AcceptPartnerTermsUseCase().execute(AcceptPartnerTermsRequest(user_id=user_id, terms=terms))


async def overview(user_id):
    return (await PartnerOverviewUseCase().execute(PartnerAccountRequest(user_id=user_id))).value


def partner_before_the_terms(database) -> Partner:
    """A partner who signed up on the site before the catalogue named a terms version."""
    user = account(database)
    partner = Partner(campaign_id=CAMPAIGN, user_id=user.uuid, bound_at=PAST)
    database[Partner.identity()].docs.append(partner.serialize())
    return partner


def test_the_tests_catalogue_names_a_version():
    assert current()


@pytest.mark.asyncio
class TestSignUp:

    @pytest.mark.parametrize("terms", [None, a_version("0.9")])
    async def test_without_the_current_version_nothing_is_made(self, terms):
        with partner_database() as database:
            response = await sign_up(account(database).uuid, terms)
            assert not stored_partners(database) and not stored_acceptances(database)
        error = response.get_error()
        assert isinstance(error, PartnerTermsNotAccepted) and error.status == 409
        assert error.data == {"terms_version": current()}

    async def test_the_acceptance_is_recorded_with_the_campaign(self):
        consent = accepted_terms(client_ip="203.0.113.7", user_agent="Mozilla/5.0")
        with partner_database() as database:
            user = account(database)
            response = (await sign_up(user.uuid, consent)).value
            (acceptance,) = stored_acceptances(database)
        assert response.created
        assert (acceptance.user_id, acceptance.campaign_id, acceptance.terms_version, acceptance.channel) == (
            user.uuid, response.campaign_id, current(), TermsChannel.WEB)
        assert (acceptance.client_ip, acceptance.user_agent) == ("203.0.113.7", "Mozilla/5.0")
        assert acceptance.accepted_at.tzinfo is not None

    async def test_a_long_user_agent_is_cut(self):
        with partner_database() as database:
            await sign_up(account(database).uuid, accepted_terms(user_agent="x" * 2000))
            (acceptance,) = stored_acceptances(database)
        assert len(acceptance.user_agent) == USER_AGENT_MAX_LENGTH

    async def test_a_partner_already_gets_his_campaign_without_accepting(self):
        with partner_database() as database:
            partner = partner_before_the_terms(database)
            response = (await sign_up(partner.user_id, None)).value
            assert not stored_acceptances(database)
        assert (response.campaign_id, response.created) == (CAMPAIGN, False)

    async def test_a_partner_already_who_accepts_has_it_recorded(self):
        with partner_database() as database:
            partner = partner_before_the_terms(database)
            await sign_up(partner.user_id, accepted_terms())
            (acceptance,) = stored_acceptances(database)
        assert (acceptance.campaign_id, acceptance.terms_version) == (CAMPAIGN, current())

    async def test_a_catalogue_without_a_version_asks_for_nothing_and_records_nothing(self):
        with partner_database() as database, partner_terms(terms_version=None):
            response = await sign_up(account(database).uuid, None)
            assert response.value.created and not stored_acceptances(database)


@pytest.mark.asyncio
class TestExistingPartnerAccepts:

    async def test_a_partner_from_before_the_terms_is_asked_until_he_accepts(self):
        with partner_database() as database:
            partner = partner_before_the_terms(database)
            before = await overview(partner.user_id)
            accepted = (await accept(partner.user_id, accepted_terms())).value
            after = await overview(partner.user_id)
        assert (before.terms_version, before.terms_accepted) == (current(), False)
        assert (accepted.campaign_id, accepted.terms_version) == (CAMPAIGN, current())
        assert after.terms_accepted

    async def test_a_newer_version_is_asked_again_and_every_acceptance_is_kept(self):
        with partner_database() as database:
            partner = partner_before_the_terms(database)
            await accept(partner.user_id, accepted_terms())
            with partner_terms(terms_version=NEWER):
                asked = await overview(partner.user_id)
                await accept(partner.user_id, a_version(NEWER))
                answered = await overview(partner.user_id)
            versions = [acceptance.terms_version for acceptance in stored_acceptances(database)]
        assert not asked.terms_accepted and answered.terms_accepted
        assert versions == [current(), NEWER]

    async def test_another_version_is_refused(self):
        with partner_database() as database:
            partner = partner_before_the_terms(database)
            response = await accept(partner.user_id, a_version("0.9"))
            assert not stored_acceptances(database)
        assert isinstance(response.get_error(), PartnerTermsNotAccepted)

    async def test_nothing_is_accepted_when_the_catalogue_names_no_version(self):
        version = current()
        with partner_database() as database, partner_terms(terms_version=None):
            partner = partner_before_the_terms(database)
            response = await accept(partner.user_id, a_version(version))
            page = await overview(partner.user_id)
            assert not stored_acceptances(database)
        assert isinstance(response.get_error(), PartnerTermsNotAccepted)
        assert (page.terms_version, page.terms_accepted) == (None, True)

    async def test_an_account_that_is_no_partner_signs_up_instead(self):
        with partner_database() as database:
            response = await accept(account(database).uuid, accepted_terms())
        assert isinstance(response.get_error(), PartnerNotBound)


class TestEndpoints:

    def test_signup_without_the_version_is_refused_with_the_current_one(self):
        with cabinet() as (client, database):
            refused = client.post("/v1/partner/signup", json={"language_code": "en"},
                                  headers=user_token(account(database).uuid))
        assert refused.status_code == 409
        assert refused.json()["errors"][0]["code"] == PartnerTermsNotAccepted.code

    def test_signup_records_the_address_and_the_agent_of_the_request(self):
        with cabinet() as (client, database):
            headers = {**user_token(account(database).uuid), "X-Real-IP": "203.0.113.7", "User-Agent": "Firefox/1"}
            signed_up = client.post("/v1/partner/signup", json={"terms_version": current()}, headers=headers)
            (acceptance,) = stored_acceptances(database)
        assert signed_up.status_code == 200 and signed_up.json()["data"]["created"] is True
        assert (acceptance.channel, acceptance.client_ip, acceptance.user_agent) == (
            TermsChannel.WEB, "203.0.113.7", "Firefox/1")

    def test_an_existing_partner_accepts_in_the_cabinet(self):
        with cabinet() as (client, database):
            headers = user_token(partner_before_the_terms(database).user_id)
            asked = client.get("/v1/partner", headers=headers).json()["data"]
            accepted = client.post("/v1/partner/terms", json={"terms_version": current()}, headers=headers)
            answered = client.get("/v1/partner", headers=headers).json()["data"]
            wrong = client.post("/v1/partner/terms", json={"terms_version": "0.9"}, headers=headers)
        assert (asked["terms_version"], asked["terms_accepted"]) == (current(), False)
        assert accepted.status_code == 200 and accepted.json()["data"]["terms_version"] == current()
        assert answered["terms_accepted"] is True
        assert wrong.status_code == 409 and wrong.json()["errors"][0]["code"] == PartnerTermsNotAccepted.code
