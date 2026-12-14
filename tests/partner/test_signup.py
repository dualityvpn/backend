"""A partner signs up in the customer bot by himself: his code, his campaign, his share link, and nothing twice."""
import asyncio
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig

from model.partner import (PARTNER_CODE_MAX_USES, Partner, campaign_of_code, is_linked_code, share_link,
                           username_code)
from model.partner.code import RANDOM_CODE_LENGTH
from model.referral import CODE_ALPHABET, CodeType, ReferralCode
from model.traffic import PackageID
from model.traffic.package_code import package_code
from model.partner import TermsChannel
from tests.partner.partners import (CAMPAIGN, accepted_terms, account, account_id, partner_database, stored_codes,
                                   stored_partners)
from usecases.api.partner import signup as signup_module
from usecases.api.partner.models import SignUpPartnerRequest
from usecases.api.partner.signup import PARTNER_SIGNED_UP_ALERT, SignUpPartnerUseCase

TELEGRAM_ID = 777001
SITE = "https://example.com"


@pytest.fixture
def alerts():
    with patch.object(signup_module, "alert", AsyncMock()) as caught, \
            patch("settings.Settings.TELEGRAM_SITE_URL", SITE):
        yield caught


async def sign_up(username: str | None = "annablog", telegram_id: int = TELEGRAM_ID):
    """The customer bot's signup of the Telegram user's account (stored by ``with_account``)."""
    return await SignUpPartnerUseCase().execute(SignUpPartnerRequest(user_id=account_id(telegram_id),
                                                                     username=username, language_code="en",
                                                                     terms=accepted_terms(TermsChannel.BOT)))


@contextmanager
def with_account(**options):
    """The partner database with the account of the Telegram user TELEGRAM_ID."""
    with partner_database(**options) as database:
        account(database, TELEGRAM_ID)
        yield database


def a_code(database, code: str, campaign_id: str | None = None) -> None:
    """A code someone made before (an operator's promo code or a person's referral code)."""
    database[ReferralCode.identity()].docs.append(ReferralCode(
        code=code, referrer_id=uuid4(), code_type=CodeType.PROMO_CODE if campaign_id else CodeType.USER_REFERRAL,
        campaign_id=campaign_id, referred_package_id=PackageID.SMALL).serialize())


class TestCodeForm:

    @pytest.mark.parametrize("username,code", [
        ("annablog", "ANNABLOG"), ("Anna2026", "ANNA2026"), ("abcd", "ABCD"), ("a23456789012", "A23456789012"),
    ])
    def test_a_clean_username_is_the_code(self, username, code):
        assert username_code(username) == code

    @pytest.mark.parametrize("username", [
        None, "", "abc", "anna_blog", "2anna", "a234567890123", "partnerjoe", "Partner1", "ann-a",
    ])
    def test_any_other_username_is_not(self, username):
        assert username_code(username) is None

    @pytest.mark.parametrize("text,linked", [
        ("ANNA", True), ("anna_blog", True), ("TECH-50", True), ("channel_news_17", True), ("ab", False),
        ("not a tag!", False), ("A" * 51, False), ("ABCD-EFGH-JKLM-NPQR", False), ("ABCDEFGHJKLMNPQR", False),
    ])
    def test_a_link_carries_promo_and_referral_codes_never_voucher_keys(self, text, linked):
        assert is_linked_code(text) is linked

    def test_the_campaign_and_the_link_of_a_code(self):
        assert campaign_of_code("creator_", "ANNA2026") == "creator_anna2026"
        assert share_link("https://dualityvpn.io/", "ANNA2026") == "https://dualityvpn.io/r/ANNA2026"


@pytest.mark.asyncio
class TestSignUp:

    async def test_the_username_becomes_the_code_and_the_campaign(self, alerts):
        terms = InstalledConfig.partners()
        with with_account() as database:
            response = await sign_up("annablog")
            (code,) = stored_codes(database)
            partner = stored_partners(database)["creator_annablog"]
        assert response.value.model_dump() == {"campaign_id": "creator_annablog", "code": "ANNABLOG",
                                               "share_link": f"{SITE}/r/ANNABLOG", "created": True}
        assert terms.campaign_prefix == "creator_"
        assert (code.code, code.campaign_id, code.code_type) == ("ANNABLOG", "creator_annablog", CodeType.PROMO_CODE)
        assert code.referred_package_id == PackageID(terms.code_bonus_package)
        assert code.referrer_package_id is None and code.max_uses == PARTNER_CODE_MAX_USES
        assert code.expires_at is None
        assert (partner.telegram_id, partner.invite_id, partner.wallet) == (TELEGRAM_ID, None, None)
        alerts.assert_awaited_once()
        assert alerts.await_args.args[1] == PARTNER_SIGNED_UP_ALERT
        assert alerts.await_args.kwargs == {"campaign": "creator_annablog", "code": "ANNABLOG"}

    @pytest.mark.parametrize("username", [None, "anna_blog", "partnerjoe"])
    async def test_without_a_clean_username_the_code_is_random(self, alerts, username):
        with with_account() as database:
            response = await sign_up(username)
            (code,) = stored_codes(database)
        assert len(code.code) == RANDOM_CODE_LENGTH and set(code.code) <= set(CODE_ALPHABET)
        assert response.value.campaign_id == f"creator_{code.code.lower()}"

    async def test_a_username_taken_as_a_code_is_not_used(self, alerts):
        with with_account() as database:
            a_code(database, "annablog")  # stored in any case, compared without case
            response = await sign_up("AnnaBlog")
        assert response.value.code != "ANNABLOG" and len(response.value.code) == RANDOM_CODE_LENGTH

    async def test_a_taken_campaign_moves_on_to_the_next_code(self, alerts):
        with with_account(indexed=True) as database:
            database[Partner.identity()].docs.append(Partner(
                campaign_id="creator_annablog", telegram_id=1, bound_at=signup_module.datetime.now()).serialize())
            response = await sign_up("annablog")
        assert response.value.created and response.value.code != "ANNABLOG"
        assert len(stored_partners(database)) == 2

    async def test_a_code_made_in_between_drops_the_campaign_and_tries_the_next(self, alerts):
        with with_account() as database:
            original = signup_module.ReferralService.create_promo_code
            calls = []

            async def made_in_between(self, code, **kwargs):
                calls.append(code)
                if len(calls) == 1:
                    a_code(database, code, campaign_id="someone_else")
                return await original(self, code, **kwargs)

            with patch.object(signup_module.ReferralService, "create_promo_code", made_in_between):
                response = await sign_up("annablog")
            partners = stored_partners(database)
        assert calls[0] == "ANNABLOG" and response.value.code == calls[1]
        assert list(partners) == [response.value.campaign_id]

    async def test_a_partner_already_gets_his_campaign_and_nothing_is_made(self, alerts):
        with with_account() as database:
            first = (await sign_up("annablog")).value
            again = (await sign_up("other_name")).value
            assert len(stored_codes(database)) == 1 and len(stored_partners(database)) == 1
        assert again.model_dump() == {**first.model_dump(), "created": False}
        alerts.assert_awaited_once()

    async def test_an_invited_partner_without_a_code_gets_his_campaign(self, alerts):
        with with_account() as database:
            database[Partner.identity()].docs.append(Partner(
                campaign_id=CAMPAIGN, telegram_id=TELEGRAM_ID, invite_id=uuid4(),
                bound_at=signup_module.datetime.now()).serialize())
            response = await sign_up("annablog")
            assert not stored_codes(database)
        assert response.value.model_dump() == {"campaign_id": CAMPAIGN, "code": None, "share_link": None,
                                               "created": False}

    async def test_an_invited_partner_with_a_promo_code_gets_it(self, alerts):
        with with_account() as database:
            database[Partner.identity()].docs.append(Partner(
                campaign_id=CAMPAIGN, telegram_id=TELEGRAM_ID, invite_id=uuid4(),
                bound_at=signup_module.datetime.now()).serialize())
            a_code(database, "ANNA", campaign_id=CAMPAIGN)
            response = await sign_up()
        assert (response.value.code, response.value.share_link) == ("ANNA", f"{SITE}/r/ANNA")

    async def test_two_signups_at_once_make_one_campaign(self, alerts):
        with with_account(indexed=True) as database:
            first, second = await asyncio.gather(sign_up("annablog"), sign_up("annablog"))
            partners = stored_partners(database)
        assert len(partners) == 1 and {first.value.created, second.value.created} == {True, False}
        assert first.value.campaign_id == second.value.campaign_id

    async def test_no_free_code_is_a_failure(self, alerts):
        with with_account(), patch.object(signup_module, "code_candidates", lambda username: iter(())):
            response = await sign_up()
        assert response.has_errors() and response.get_error().status == 500


def test_the_code_package_is_a_stored_package():
    assert package_code(PackageID(InstalledConfig.partners().code_bonus_package))
