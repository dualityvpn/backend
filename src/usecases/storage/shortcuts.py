from uuid import UUID

from model.account import UserAccount
from model.account import UserSession
from model.vpn.region import VPNRegion
from model.vpn.server import VPNServer
from model.vpn.access import VPNAUserAccess
from model.referral import ReferralCode, ReferralRecord, CampaignUsage
from model.referral.deferred_reward import DeferredReferrerReward
from model.payments.external import ExternalPayment
from model.payments.telegram_stars import TelegramStarsPayment
from model.voucher import VoucherBatch, VoucherKey
from model.partner import (FollowerPremiumTrial, Partner, PartnerAccount, PartnerInvite, PartnerLink, PartnerLinkEntry,
                           PartnerPayout, PartnerSale, PartnerTermsAcceptance)
from sdk.repository.mongo import MongoRepository
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.storage import get_db_gateway
from settings import Settings


def get_user_storage():
    return MongoRepository(
        instance=UserAccount,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_session_storage():
    return MongoRepository(
        instance=UserSession,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_server_storage():
    return MongoRepository(
        instance=VPNServer,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_region_storage():
    return MongoRepository(
        instance=VPNRegion,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_vpn_access_storage():
    return MongoRepository(
        instance=VPNAUserAccess,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def cache_storage():
    return get_db_gateway(
        **Settings.REDIS_DATABASE
    )


def redis_stream():
    return get_db_gateway(
        **Settings.REDIS_DATABASE
    )


def get_referral_code_storage():
    return MongoRepository(
        instance=ReferralCode,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_referral_record_storage():
    return MongoRepository(
        instance=ReferralRecord,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )

def get_campaign_usage_storage():
    return MongoRepository(
        instance=CampaignUsage,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_deferred_reward_storage():
    return MongoRepository(
        instance=DeferredReferrerReward,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )

def get_external_payment_storage():
    return MongoRepository(
        instance=ExternalPayment,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_telegram_stars_payment_storage():
    return MongoRepository(
        instance=TelegramStarsPayment,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_voucher_key_storage():
    return MongoRepository(
        instance=VoucherKey,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_voucher_batch_storage():
    return MongoRepository(
        instance=VoucherBatch,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_sale_storage():
    return MongoRepository(
        instance=PartnerSale,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_account_storage():
    return MongoRepository(
        instance=PartnerAccount,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_follower_premium_trial_storage():
    return MongoRepository(
        instance=FollowerPremiumTrial,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_terms_acceptance_storage():
    return MongoRepository(
        instance=PartnerTermsAcceptance,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_storage():
    return MongoRepository(
        instance=Partner,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_invite_storage():
    return MongoRepository(
        instance=PartnerInvite,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_payout_storage():
    return MongoRepository(
        instance=PartnerPayout,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_link_storage():
    return MongoRepository(
        instance=PartnerLink,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


def get_partner_link_entry_storage():
    return MongoRepository(
        instance=PartnerLinkEntry,
        gateway=get_db_gateway(
            **Settings.MONGO_DATABASE
        )
    )


async def set_user_fields(uuid: UUID, changes: dict, where: dict | None = None) -> None:
    """Write only ``changes`` to the account ($set), and only while it matches ``where``."""
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"uuid": str(uuid)}))
    for field, value in (where or {}).items():
        spec.add(QueryBuilder({field: value}))
    await get_user_storage().update_custom(spec=spec, custom_update_set={"$set": changes})
