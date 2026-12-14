from pydantic_extra_types.country import CountryAlpha2
from typing import Self, Literal

from model.account import UserAccount
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.geolocation import LocationInfo
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import get_server_storage, get_region_storage
from usecases.api.vpn.base import BaseVPNUseCase
from model.vpn.server import VPNServer
from model.vpn.region import VPNRegion

# Countries the geosite file (deps/downloads.lock) has a `category-<cc>` of: a rule for one of them also
# matches its sites by domain, so they are offered as a source to every caller.
GEOSITE_COUNTRIES: frozenset[str] = frozenset({"RU", "CN", "IR"})


class GetAvailableRoutesRequest(BaseUseCaseRequest):
    token: Token
    location: LocationInfo


class GetAvailableRoutesResponse(BaseUseCaseResponseData):
    routes: dict[CountryAlpha2, list[Literal["direct_out"] | CountryAlpha2]]


class GetAvailableRoutesUseCase(BaseVPNUseCase):


    async def __execute__(
            self: Self,
            request: GetAvailableRoutesRequest,
    ) -> BaseUseCaseResponse[GetAvailableRoutesResponse]:
        user: UserAccount = await self.find_user_by_user_id(request.token.user_id)
        routes = await self.generate_from_current_infra(
            location=request.location,
            is_premium=user.tier.is_premium
        )
        return BaseUseCaseResponse(GetAvailableRoutesResponse(routes=routes))   # noqa

    @classmethod
    async def generate_from_current_infra(
        cls,
        is_premium: bool,
        location: LocationInfo | None
    ) -> dict[str, list[str]]:
        """
        Builds the available routes from the current infrastructure.

        Args:
            location: the user's country, from the request
            is_premium: whether the user has a paid plan (user.tier.is_premium)

        Returns:
            dict whose key is the country_code of the entry region and
            whose value is ["direct_out"] plus every available exit country
        """
        # 1. Available regions
        region_query = AndQueryUnit()
        region_query.add(QueryBuilder({"is_available": True, "servers": {"$ne": []}}))
        if not is_premium:
            region_query.add(QueryBuilder({"is_premium": False}))
        regions: list[VPNRegion] = await get_region_storage().list(spec=region_query)

        # 2. Available servers that are not bridges
        server_query = AndQueryUnit()
        server_query.add(QueryBuilder({"is_available": True}))
        server_query.add(QueryBuilder({"is_bridge": {"$ne": True}}))
        if not is_premium:
            server_query.add(QueryBuilder({"is_premium": False}))
        servers: list[VPNServer] = await get_server_storage().list(spec=server_query)

        # 3. The servers' country codes
        server_countries: set[str] = {s.country_code for s in servers if s.country_code}

        # 4. Keep the regions that have such servers
        available_countries: set[str] = set()
        for region in regions:
            if region.country_code in server_countries:
                available_countries.add(region.country_code)

        # 5. Entry regions
        entry_regions: set[str] = set(available_countries)

        # Countries with a geosite category of their own are sources wherever the caller is
        entry_regions.update(GEOSITE_COUNTRIES)

        # Add the user's country as an entry when it is not among the available ones
        user_country = "UNKNOWN" if not location else location.country_code
        if user_country and user_country != "UNKNOWN" and user_country not in available_countries:
            entry_regions.add(user_country)

        # 6. Build the routes
        sorted_countries = sorted(available_countries)
        routes: dict[str, list[str]] = {}

        for region in entry_regions:
            routes[region] = ["direct_out"] + sorted_countries

        return routes