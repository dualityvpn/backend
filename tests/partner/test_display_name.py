"""
The partner's display name: set in the site's cabinet, shown on the follower page of his code ("<name> recommends
Duality VPN"). The page's lookup answers the same for every code that has no name to show, so it tells nobody which
codes exist.
"""
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from duality_config.catalog import InstalledConfig

from model.partner import DisplayNameNotValid, Partner, normalized_display_name
from model.referral import CodeType, ReferralCode
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from settings import Settings
from tests.partner.partners import CAMPAIGN, NOT_A_PARTNER, account, partner_database, stored_partners
from tests.partner.test_cabinet import cabinet
from tests.voucher.test_endpoints import user_token
from usecases.api.partner.display_name import PartnerPublicUseCase, SetPartnerDisplayNameUseCase
from usecases.api.partner.exceptions import InvalidDisplayName, PartnerNotBound
from usecases.api.partner.models import PartnerPublicRequest, SetPartnerDisplayNameRequest

CODE = "ANNA"
# The example catalogue's follower premium trial: every code's page shows it.
TRIAL_DAYS = InstalledConfig.partners().follower_premium_trial.days
BOUND_AT = datetime(2026, 3, 10, tzinfo=UTC)


def a_partner(database, display_name: str | None = None, campaign_id: str = CAMPAIGN) -> Partner:
    """A partner who signed up on the site, with an account of its own."""
    partner = Partner(campaign_id=campaign_id, user_id=account(database).uuid, bound_at=BOUND_AT,
                      display_name=display_name)
    database[Partner.identity()].docs.append(partner.serialize())
    return partner


def a_code(database, code: str = CODE, campaign_id: str | None = CAMPAIGN,
           code_type: CodeType = CodeType.PROMO_CODE) -> ReferralCode:
    """A code as the referral service stores it: upper case."""
    stored = ReferralCode(code=code.upper(), code_type=code_type, campaign_id=campaign_id,
                          referred_package_id=package_code(PackageID.SMALL))
    database[ReferralCode.identity()].docs.append(stored.serialize())
    return stored


async def set_name(user_id, name: str | None):
    return await SetPartnerDisplayNameUseCase().execute(SetPartnerDisplayNameRequest(user_id=user_id,
                                                                                     display_name=name))


async def public(code: str) -> str | None:
    response = await PartnerPublicUseCase().execute(PartnerPublicRequest(code=code))
    assert not response.has_errors()
    return response.value.display_name


class TestNormalizedDisplayName:

    @pytest.mark.parametrize("text,name", [
        ("Anna", "Anna"),
        ("  Anna   K.  ", "Anna K."),
        ("Тех_Обзор-2", "Тех_Обзор-2"),
        ("O'Brien", "O'Brien"),
        ("ゆうき", "ゆうき"),
        ("v2.0 reviews", "v2.0 reviews"),
    ])
    def test_a_name_is_trimmed_and_its_spaces_collapsed(self, text, name):
        assert normalized_display_name(text) == name

    @pytest.mark.parametrize("text", [None, "", "   "])
    def test_nothing_clears_it(self, text):
        assert normalized_display_name(text) is None

    @pytest.mark.parametrize("text", [
        "A",  # too short
        "x" * 33,  # too long
        "Anna!",
        "<b>Anna</b>",
        "anna.com",
        "Visit www.example",
        "https://example",
        "Anna@mail",
    ])
    def test_anything_else_is_refused(self, text):
        with pytest.raises(DisplayNameNotValid):
            normalized_display_name(text)


@pytest.mark.asyncio
class TestSetDisplayName:

    async def test_the_partner_sets_and_clears_it(self):
        with partner_database() as database:
            partner = a_partner(database)
            set_answer = (await set_name(partner.user_id, "  Anna  Tech ")).value
            again = (await set_name(partner.user_id, "Anna Tech")).value
            stored = stored_partners(database)[CAMPAIGN].display_name
            cleared = (await set_name(partner.user_id, "")).value
            after_clearing = stored_partners(database)[CAMPAIGN].display_name

        assert set_answer.display_name == "Anna Tech" and set_answer.changed is True
        assert again.changed is False and stored == "Anna Tech"
        assert cleared.display_name is None and cleared.changed is True and after_clearing is None

    async def test_text_that_is_no_name_is_refused_and_nothing_is_written(self):
        with partner_database() as database:
            partner = a_partner(database, display_name="Anna")
            response = await set_name(partner.user_id, "anna.com")
            stored = stored_partners(database)[CAMPAIGN].display_name

        assert isinstance(response.get_error(), InvalidDisplayName) and stored == "Anna"

    async def test_an_account_that_is_no_partner_is_told_so(self):
        with partner_database() as database:
            response = await set_name(account(database).uuid, "Anna")

        assert isinstance(response.get_error(), PartnerNotBound)


@pytest.mark.asyncio
class TestPublicLookup:

    async def test_a_partners_code_in_any_case_gives_its_name(self):
        with partner_database() as database:
            a_partner(database, display_name="Anna Tech")
            a_code(database)
            names = [await public(CODE), await public(CODE.lower())]

        assert names == ["Anna Tech", "Anna Tech"]

    async def test_every_code_without_a_name_to_show_answers_the_same(self):
        prefix = InstalledConfig.partners().campaign_prefix
        with partner_database() as database:
            a_partner(database)  # no display name
            a_code(database)
            a_partner(database, display_name="Boris", campaign_id=NOT_A_PARTNER)
            a_code(database, "SPRING", campaign_id=NOT_A_PARTNER)
            a_code(database, "ORPHAN", campaign_id=f"{prefix}orphan")
            a_code(database, "FRIEND", campaign_id=None, code_type=CodeType.USER_REFERRAL)
            names = [await public(code) for code in (CODE, "SPRING", "ORPHAN", "FRIEND", "UNKNOWN", "no", "a b",
                                                     "x" * 80)]

        assert names == [None] * 8


class TestEndpoints:

    def test_the_partner_sets_a_name_and_the_page_reads_it_without_a_token(self):
        with cabinet() as (client, database):
            partner = a_partner(database)
            a_code(database)
            headers = user_token(partner.user_id)
            refused = client.put("/v1/partner/profile", json={"display_name": "anna.com"}, headers=headers)
            set_answer = client.put("/v1/partner/profile", json={"display_name": "Anna Tech"}, headers=headers)
            overview = client.get("/v1/partner", headers=headers)
            known = client.get(f"/v1/partner/public/{CODE.lower()}")
            unknown = client.get("/v1/partner/public/NOSUCHCODE")
            malformed = client.get("/v1/partner/public/no%20code")

        assert refused.status_code == 422 and refused.json()["errors"][0]["code"] == InvalidDisplayName.code
        assert set_answer.status_code == 200 and set_answer.json()["data"] == {
            "campaign_id": CAMPAIGN, "display_name": "Anna Tech", "changed": True}
        assert overview.json()["data"]["display_name"] == "Anna Tech"
        assert known.status_code == 200 and known.json()["data"] == {"display_name": "Anna Tech",
                                                                  "premium_trial_days": TRIAL_DAYS}
        assert unknown.status_code == malformed.status_code == 200
        assert unknown.json() == malformed.json() and unknown.json()["data"] == {"display_name": None,
                                                                                "premium_trial_days": TRIAL_DAYS}

    def test_setting_a_name_needs_a_token(self):
        with cabinet() as (client, _):
            assert client.put("/v1/partner/profile", json={"display_name": "Anna"}).status_code in (401, 403)

    def test_the_lookup_is_limited_per_client_address(self):
        limit = Settings.RATE_LIMIT_PARTNER_PUBLIC_REQUESTS
        with cabinet() as (client, _):
            statuses = [client.get("/v1/partner/public/UNKNOWN").status_code for _ in range(limit + 1)]

        assert statuses == [200] * limit + [429]


def test_the_lookup_limiter_holds_whatever_the_switch_says():
    from sdk.security.rate_limiter import partner_public_rate_limiter
    with patch.object(Settings, "RATE_LIMIT_ENABLED", False):
        assert partner_public_rate_limiter.always_on and partner_public_rate_limiter.fail_open
