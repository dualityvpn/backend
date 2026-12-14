"""A partner's code entered queues a write of the follower attribute; any other code does not, and a queue failure
never fails the entry (docs/PARTNERS.md, "In the apps: the Adapty attribute")."""
from uuid import uuid4

import pytest

from model.referral import CodeType, ReferralCode
from model.traffic.package import PackageID
from tests.partner.partners import CAMPAIGN
from tests.partner.test_follower_attribute import queue  # noqa: F401 (fixture)
from usecases.api.referral.service import ReferralService


@pytest.fixture
def partner_code(system_user_id) -> ReferralCode:
    """A partner's code (its campaign has the catalogue's campaignPrefix)."""
    return ReferralCode(code="ANNA", referrer_id=system_user_id, code_type=CodeType.PROMO_CODE, campaign_id=CAMPAIGN,
                        referred_package_id=PackageID.SMALL, max_uses=1000)


@pytest.mark.asyncio
class TestCodeEntry:

    async def test_a_partners_code_queues_a_run(self, queue, mock_storage, partner_code):  # noqa: F811
        user_id = uuid4()
        mock_storage['code'].data.append(partner_code)

        await ReferralService().process_referral(partner_code, user_id)

        queue.assert_awaited_once_with(user_id)

    async def test_another_campaigns_code_queues_nothing(self, queue, mock_storage, sample_promo_code):  # noqa: F811
        mock_storage['code'].data.append(sample_promo_code)

        await ReferralService().process_referral(sample_promo_code, uuid4())

        queue.assert_not_awaited()

    async def test_a_persons_referral_code_queues_nothing(self, queue, mock_storage,  # noqa: F811
                                                         sample_user_referral_code):
        mock_storage['code'].data.append(sample_user_referral_code)

        await ReferralService().process_referral(sample_user_referral_code, uuid4())

        queue.assert_not_awaited()

    async def test_a_queue_failure_does_not_fail_the_entry(self, queue, mock_storage, partner_code):  # noqa: F811
        queue.side_effect = ConnectionError("redis down")
        user_id = uuid4()
        mock_storage['code'].data.append(partner_code)

        record = await ReferralService().process_referral(partner_code, user_id)

        assert (record.referred_id, record.campaign_id) == (user_id, CAMPAIGN)
