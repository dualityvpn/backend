from fastapi import APIRouter, Body, Depends, Request, Response, Security

from model.account import AccessScopes
from model.partner import LINK_NAME_MAX_LENGTH, TermsChannel, link_counter_key
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.security.rate_limiter import (RateLimitExceeded, partner_change_rate_limiter, partner_click_rate_limiter,
                                       partner_link_click_cap, partner_public_rate_limiter)
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.web.dependencies.location import client_ip
from sdk.web.rest.response import APIResponse, RestApiInterface
from settings import Settings
from usecases.api.partner.display_name import PartnerPublicUseCase, SetPartnerDisplayNameUseCase
from usecases.api.partner.keys import ListPartnerKeysUseCase
from usecases.api.partner.links import (ArchivePartnerLinkUseCase, CreatePartnerLinkUseCase, ListPartnerLinksUseCase,
                                        RecordPartnerLinkClickUseCase)
from usecases.api.partner.models import (AcceptPartnerTermsRequest, AcceptPartnerTermsResponse,
                                         ArchivePartnerLinkResponse, CreatePartnerLinkRequest, PartnerAccountRequest,
                                         PartnerKeysResponse, PartnerLinkClickRequest, PartnerLinkClickResponse,
                                         PartnerLinkRequest, PartnerLinksResponse, PartnerLinkView,
                                         PartnerOverviewResponse,
                                         PartnerPublicRequest, PartnerPublicResponse, PartnerTermsConsent,
                                         RequestPartnerPayoutResponse,
                                         SetPartnerDisplayNameRequest, SetPartnerDisplayNameResponse,
                                         SetPartnerWalletRequest, SetPartnerWalletResponse, SignUpPartnerRequest,
                                         SignUpPartnerResponse)
from usecases.api.partner.overview import PartnerOverviewUseCase
from usecases.api.partner.request_payout import RequestPartnerPayoutUseCase
from usecases.api.partner.signup import SignUpPartnerUseCase
from usecases.api.partner.terms import AcceptPartnerTermsUseCase
from usecases.api.partner.wallet import SetPartnerWalletUseCase

router_v1 = APIRouter(prefix="/v1/partner")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

# An EVM address is 42 characters; room for surrounding spaces, which are trimmed.
WALLET_MAX_LENGTH = 64
# A display name is at most 32 characters once its whitespace is collapsed; room for the spaces trimmed.
DISPLAY_NAME_MAX_LENGTH = 64
# A Partner Terms version, "1.0": room for a long one.
TERMS_VERSION_MAX_LENGTH = 16


def web_terms_consent(terms_version: str, request: Request) -> PartnerTermsConsent:
    """The partner's acceptance of ``terms_version`` in the site cabinet, with the request's address and agent."""
    return PartnerTermsConsent(version=terms_version, channel=TermsChannel.WEB, client_ip=client_ip(request),
                               user_agent=request.headers.get("User-Agent"))

tags_metadata = [
    {
        "name": "Partner",
        "description": "The partner cabinet of the signed-in account: its code, sales, wallet and payouts "
                       "(docs/PARTNERS.md)",
    }
]


@router_v1.get("", response_model=APIResponse[PartnerOverviewResponse], tags=["Partner"])
async def partner_overview(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    The account's partner campaign over all time: its code and share link, customers, earnings, balance, recent
    sales, payouts and whether a payout can be requested now, and whether it accepted the current Partner Terms
    (`terms_version`, `terms_accepted`). 404 (16004) when the account is no partner.
    """
    response = await PartnerOverviewUseCase().execute(PartnerAccountRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)


@router_v1.post("/signup", response_model=APIResponse[SignUpPartnerResponse], tags=["Partner"])
async def partner_signup(
    request: Request,
    language_code: str | None = Body(default=None, embed=True, max_length=16,
                                     description="The language of the partner's messages"),
    terms_version: str | None = Body(default=None, embed=True, max_length=TERMS_VERSION_MAX_LENGTH,
                                     description="The Partner Terms version the partner accepted (the "
                                                 "catalogue's partners.termsVersion)"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Make the account a partner: a code of its own and its share link. An account that is a partner already gets its
    campaign back (`created` false), nothing is made. When the catalogue names a Partner Terms version, a new
    partner must send it as `terms_version` (409, 16018, with the current version in `data`, otherwise); the
    acceptance is recorded with the request's address and User-Agent.
    """
    await partner_change_rate_limiter.hit(str(token.user_id))
    terms = web_terms_consent(terms_version, request) if terms_version is not None else None
    use_case_request = SignUpPartnerRequest(user_id=token.user_id, language_code=language_code, terms=terms)
    response = await SignUpPartnerUseCase().execute(use_case_request)
    return RestApiInterface.make_response(response)


@router_v1.post("/terms", response_model=APIResponse[AcceptPartnerTermsResponse], tags=["Partner"])
async def partner_terms(
    request: Request,
    terms_version: str = Body(embed=True, max_length=TERMS_VERSION_MAX_LENGTH,
                              description="The Partner Terms version the partner accepted"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Accept the current Partner Terms as a partner already (one who signed up before them, or before a new version).
    404 (16004) when the account is no partner, 409 (16018) for another version than the catalogue's current one.
    """
    await partner_change_rate_limiter.hit(str(token.user_id))
    use_case_request = AcceptPartnerTermsRequest(user_id=token.user_id,
                                                 terms=web_terms_consent(terms_version, request))
    response = await AcceptPartnerTermsUseCase().execute(use_case_request)
    return RestApiInterface.make_response(response)


@router_v1.put("/wallet", response_model=APIResponse[SetPartnerWalletResponse], tags=["Partner"])
async def partner_wallet(
    wallet: str = Body(embed=True, max_length=WALLET_MAX_LENGTH, description="An address for USDC on Polygon (PoS)"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """Set the wallet payouts go to. 422 (16005) when it is no address for USDC on Polygon (PoS)."""
    await partner_change_rate_limiter.hit(str(token.user_id))
    response = await SetPartnerWalletUseCase().execute(SetPartnerWalletRequest(user_id=token.user_id, wallet=wallet))
    return RestApiInterface.make_response(response)


@router_v1.post("/payout", response_model=APIResponse[RequestPartnerPayoutResponse], tags=["Partner"])
async def partner_payout(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Request the payout of the whole available balance. 409 (16006) while a request is open, without a wallet and
    below the minimum payout.
    """
    await partner_change_rate_limiter.hit(str(token.user_id))
    response = await RequestPartnerPayoutUseCase().execute(PartnerAccountRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)


@router_v1.put("/profile", response_model=APIResponse[SetPartnerDisplayNameResponse], tags=["Partner"])
async def partner_profile(
    display_name: str | None = Body(embed=True, max_length=DISPLAY_NAME_MAX_LENGTH,
                                    description="The name the follower page shows; null or blank clears it"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """Set the name the follower page of the partner's code shows. 422 (16012) when it is no display name."""
    await partner_change_rate_limiter.hit(str(token.user_id))
    request = SetPartnerDisplayNameRequest(user_id=token.user_id, display_name=display_name)
    response = await SetPartnerDisplayNameUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/public/{code}", response_model=APIResponse[PartnerPublicResponse], tags=["Partner"],
               dependencies=[Depends(partner_public_rate_limiter)])
async def partner_public(code: str) -> Response:
    """
    What the site's follower page of a code shows of its partner, without a token: the display name, and
    `premium_trial_days`, the days of Premium free a partner's code gives (the same for every code; null: none). The
    same answer, with no name, for an unknown code, a code of no partner and a partner without a name.
    """
    response = await PartnerPublicUseCase().execute(PartnerPublicRequest(code=code))
    return RestApiInterface.make_response(response)


@router_v1.get("/links", response_model=APIResponse[PartnerLinksResponse], tags=["Partner"])
async def partner_links(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    The partner's active tracked links, newest first, with their clicks, code entries and paying accounts, and what
    came by the code through no link.
    """
    response = await ListPartnerLinksUseCase().execute(PartnerAccountRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)


@router_v1.post("/links", response_model=APIResponse[PartnerLinkView], tags=["Partner"])
async def partner_link_create(
    name: str = Body(embed=True, max_length=LINK_NAME_MAX_LENGTH * 2, description="What the partner calls it"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    A new tracked link. 422 (16013) for a blank or too long name, 409 (16014) with the most active links, 409 (16016)
    for a campaign without a code.
    """
    await partner_change_rate_limiter.hit(str(token.user_id))
    response = await CreatePartnerLinkUseCase().execute(CreatePartnerLinkRequest(user_id=token.user_id, name=name))
    return RestApiInterface.make_response(response)


@router_v1.delete("/links/{slug}", response_model=APIResponse[ArchivePartnerLinkResponse], tags=["Partner"])
async def partner_link_archive(
    slug: str,
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """Remove a tracked link: archived, its counts kept. 404 (16015) for no active link with the slug."""
    await partner_change_rate_limiter.hit(str(token.user_id))
    response = await ArchivePartnerLinkUseCase().execute(PartnerLinkRequest(user_id=token.user_id, slug=slug))
    return RestApiInterface.make_response(response)


@router_v1.get("/keys", response_model=APIResponse[PartnerKeysResponse], tags=["Partner"])
async def partner_keys(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    The voucher keys an operator gave the partner to give away, each with its status and when it was redeemed (never
    by whom). Active first. 404 (16004) when the account is no partner.
    """
    response = await ListPartnerKeysUseCase().execute(PartnerAccountRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)


@router_v1.post("/public/{code}/links/{slug}/click", response_model=APIResponse[PartnerLinkClickResponse],
                tags=["Partner"], dependencies=[Depends(partner_click_rate_limiter)])
async def partner_link_click(code: str, slug: str) -> Response:
    """
    A visit of a link page (/r/<CODE>/<slug>), reported by the site, without a token. The same answer whether or not
    the link exists or the click was counted; a link counts at most RATE_LIMIT_PARTNER_LINK_CLICKS a window.
    """
    try:
        await partner_link_click_cap.hit(link_counter_key(code, slug))
    except RateLimitExceeded:
        return RestApiInterface.make_response(BaseUseCaseResponse(PartnerLinkClickResponse()))
    response = await RecordPartnerLinkClickUseCase().execute(PartnerLinkClickRequest(code=code, slug=slug))
    return RestApiInterface.make_response(response)
