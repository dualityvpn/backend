from model.account import UserAccount, UserType
from sdk.usecase.use_case import BaseUseCase
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import get_user_storage
from typing import Literal
from pydantic import BaseModel, Field
from enum import Enum
from uuid import UUID
from settings import Settings
from interfaces import UserTrafficInterface
from model.traffic.package import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from pydantic_extra_types.country import CountryAlpha2
from .exceptions import (
    BaseVPNAvailabilityException,
    UserMustCompleteChallengeBeforeConnecting,
    UserIsSuspended,
)
from ..auth.exceptions import (
    PrivacyPolicyNotAcceptedException,
    TermsOfServiceNotAcceptedException,
    BandwidthPolicyNotAcceptedException
)


class RuleType(Enum):
    COUNTRY: str = "country"


class RouteDirection(Enum):
    DIRECT_OUT: str = "direct_out"
    VPN: str = "vpn"


class RouteRule(BaseModel):
    data: CountryAlpha2
    type: RuleType
    direction: RouteDirection


class RoutingMode(Enum):
    # Route Only requested regions through VPN
    EXCLUSIVE = "exclusive"
    # Route All requests through requested region,
    # and add inclusive routing for requested routing rules
    INCLUSIVE = "inclusive"


class Routing(BaseModel):
    mode: RoutingMode = Field(default=RoutingMode.INCLUSIVE)
    geo: dict[CountryAlpha2, CountryAlpha2 | Literal["direct_out"]] = Field(default_factory=dict)

    def flat_routes(self) -> set[str]:
        routes = set()
        for _from, _to in self.geo.items():
            routes.add(_from)
            routes.add(_to)
        return routes


class BaseVPNUseCase(BaseUseCase):

    TROJAN_SERVER_MOCK_UUID: str = "9a8a7973-66ab-4c5c-8dd5-178010fb9993"

    DIRECT_OUT_TAG = "direct_out"
    BLACKHOLE_TAG = "blackhole"
    PROXY_GROUP = "proxied_"
    DIRECT_GROUP = "straight_"
    BRIDGE_GROUP = "bridge_"

    BALANCER_STRATEGY_LEAST_PING = "leastPing"
    BALANCER_STRATEGY_ROUNDROBIN = "roundrobin"


    @classmethod
    async def find_user_by_user_id(cls, user_id: UUID) -> UserAccount:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(user_id)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=q)

    @classmethod
    async def set_default_limit(cls, user: UserAccount):
        if not Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
            return
        if not user.tier.limited_traffic:
            return
        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        if await traffic_interface.current_limit():
            return
        package: DataPackage = package_factory(package_id=PackageID.DEFAULT)
        await traffic_interface.add_package(package, as_new=True)

    @staticmethod
    def check_user(user: UserAccount):
        if not user:
            raise BaseVPNAvailabilityException(status=400, message="Invalid session")
        if user.waiting_for_approval and not user.email_approved:
            raise UserMustCompleteChallengeBeforeConnecting(status=403)
        if user.is_suspended:
            raise UserIsSuspended()
        if not user.legal_info.is_accepted_tos:
            raise TermsOfServiceNotAcceptedException()
        if not user.legal_info.is_accepted_privacy_policy:
            raise PrivacyPolicyNotAcceptedException()
        if not user.legal_info.is_accepted_bandwidth_policy:
            raise BandwidthPolicyNotAcceptedException()

    _cached_admin_user: UserAccount | None = None

    @classmethod
    def admin_user(cls) -> UserAccount:
        if cls._cached_admin_user is None:
            cls._cached_admin_user = UserAccount.new(
                email="system@example.com",
                plain_password="inmemorymock",
                is_accepted_tos=True,
                is_accepted_privacy_policy=True,
                is_accepted_bandwidth_policy=True,
                must_complete_challenge=False,
                uuid=UUID(Settings.SYSTEM_USER_UUID),
                device=None,
                user_type=UserType.SYSTEM
            )
        return cls._cached_admin_user
