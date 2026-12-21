import logging
import json

from sdk.storage import get_db_gateway
from fastapi import FastAPI, Response
from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from application.web.tools import ERROR_PAGE, not_found, render

from sdk.usecase import ApplicationError
from pydantic import ValidationError as PydanticValidationError

from elasticapm.contrib.starlette import make_apm_client, ElasticAPM
from sdk.web.rest.response import RestApiInterface, ErrorApiResponse
from sdk.web.middleware import AccessLogMiddleware, loggable_path

from settings import Settings

from firebase_admin import credentials, initialize_app

logger = logging.getLogger(__name__)

__APPLICATION = None
__APP_VARS = {
    # see startup/shutdown app events
}




def validation_error_response(exc: Exception, errors: list, code: int) -> Response:
    e = ApplicationError(
        inner_exception=exc,
        error_source="internal",
        code=code,
        message=errors[0]["msg"],
        data={
            "errors": errors,
        },
        status=400
    )
    return RestApiInterface.build_from_exception(e)


def get_application() -> FastAPI:
    from application.setup.logging import __setup_logging__
    __setup_logging__()

    from .endpoints.auth import tags_metadata as account_tags
    from .endpoints.profile import tags_metadata as profile_tags
    from .endpoints.referral import tags_metadata as referral_tags
    from .endpoints.voucher import tags_metadata as voucher_tags
    from .endpoints.code import tags_metadata as code_tags
    from .endpoints.partner import tags_metadata as partner_tags
    from .endpoints.admin import tags_metadata as admin_tags
    from .endpoints.telegram import tags_metadata as telegram_tags
    from .endpoints.subscription import tags_metadata as subscription_tags
    from .endpoints.payment_methods import tags_metadata as payment_method_tags

    tags = list()
    for tag in (
        account_tags, profile_tags, referral_tags, voucher_tags, code_tags, partner_tags, admin_tags, telegram_tags,
        subscription_tags, payment_method_tags,
    ):
        tags.extend(tag)

    global __APPLICATION
    if __APPLICATION:
        return __APPLICATION

    __APPLICATION = FastAPI(
        debug=Settings.DEBUG,
        middleware=[],
        responses={
            # V3 Validation Error Override for swagger
            422: {
                "description": "Validation Error",
                "model": ErrorApiResponse
            }
        },
        openapi_tags=tags
    )
    __setup_tracing(__APPLICATION)

    __APPLICATION.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "*",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Access logging: method, path, status, duration; no client address
    __APPLICATION.add_middleware(AccessLogMiddleware)

    @__APPLICATION.exception_handler(404)
    async def custom_404_handler(request, __):
        return not_found(request)

    @__APPLICATION.exception_handler(500)
    async def custom_500_handler(request, __):
        return render(ERROR_PAGE, request, status_code=500)

    @__APPLICATION.exception_handler(json.decoder.JSONDecodeError)
    async def invalid_body_exception_handler(request, exc):
        e = ApplicationError(
            inner_exception=exc,
            error_source="internal",
            code=40001,
            message=f"Invalid body {str(exc)}",
            status=400
        )
        return RestApiInterface.build_from_exception(e)

    @__APPLICATION.exception_handler(RequestValidationError)
    async def validation_exception_handler(request, exc):
        # The input can be a password and the context can hold an exception object; neither is sent back.
        errors: list = []
        for error in exc.errors():
            error = dict(error)
            error.pop("input", None)
            error.pop("ctx", None)
            errors.append(error)
        logger.warning(f"Request validation error {request.method} {loggable_path(request.url.path)}: {errors}")
        return validation_error_response(exc, errors=errors, code=40002)

    @__APPLICATION.exception_handler(HTTPException)
    async def http_exception_override_handler(request, exc):
        e = ApplicationError(
            inner_exception=exc,
            error_source="internal",
            code=0,
            message=exc.detail,
            data={
            },
            status=exc.status_code
        )
        return RestApiInterface.build_from_exception(e)

    @__APPLICATION.exception_handler(PydanticValidationError)
    async def pydantic_exception_handler(request, exc):
        # The context can hold the raised exception object, which is not JSON;
        # the input can be a password and is not sent back.
        errors: list = exc.errors(include_context=False, include_input=False)
        return validation_error_response(exc, errors=errors, code=40003)

    @__APPLICATION.on_event("shutdown")
    async def on_shutdown():
        logger.info("Web Application Graceful shutdown...")
        # Close Telegram herald's aiohttp session to prevent "Unclosed connector" errors
        from adapters.telegram import get_herald
        try:
            await get_herald().close()
        except Exception as e:
            logger.warning(f"Error closing herald session: {e}")
        logger.info("Bye!")

    @__APPLICATION.on_event("startup")
    async def on_startup():
        from application.setup.secrets import require_secrets
        require_secrets()
        from application.setup.catalog import require_catalog
        require_catalog()
        __register_blueprint()
        gateway = get_db_gateway(**Settings.REDIS_DATABASE)
        if Settings.FIREBASE_SETTINGS:
            cred = credentials.Certificate(Settings.FIREBASE_SETTINGS)
            initialize_app(cred)
        else:
            logger.error(
                "FIREBASE_SETTINGS is not configured (expected from Vault); "
                "Firebase auth and push notifications are disabled"
            )
        await gateway.ping()
        # Indexes the service depends on; in the background, never blocks start-up.
        from application.setup.indexes import ensure_indexes
        from sdk.utils import fire_and_forget
        fire_and_forget(ensure_indexes(), name="ensure_indexes")
        # The customer bot's registration with Telegram, from this environment's
        # settings; only what differs is set. In the background, best-effort.
        from usecases.api.telegram_bot.setup import ensure_bot_registered
        fire_and_forget(ensure_bot_registered(), name="ensure_bot_registered")
        logger.info("On startup routine complete: App is ready")

    return __APPLICATION


def __register_blueprint():
    app = get_application()
    from .endpoints.wellknown import router_v1 as well_known_router_v1

    from .endpoints.auth import router_v1 as account_router_v1
    from .endpoints.profile import router_v1 as profile_router_v1
    from .endpoints.referral import router_v1 as referral_router_v1
    from .endpoints.voucher import router_v1 as voucher_router_v1
    from .endpoints.code import router_v1 as code_router_v1
    from .endpoints.partner import router_v1 as partner_router_v1
    from .endpoints.vpn import router_v1 as vpn_router_v1
    from .endpoints.vpn import router_v2 as vpn_router_v2
    from .endpoints.vpn import router_v3 as vpn_router_v3
    from .endpoints.vpn import router_v4 as vpn_router_v4
    from .endpoints.payments import router_v1 as payments_router_v1
    from .endpoints.payments import router_v2 as payments_router_v2
    from .endpoints.payment_methods import router_v1 as payment_methods_router_v1

    from .endpoints.client import router_v1 as client_config_router_v1
    from .endpoints.discover import router_v1 as discovery_router_v1
    from .endpoints.admin import router_v1 as service_management_router_v1
    from .endpoints.telegram import webhook_router_v1 as telegram_webhook_router_v1
    from .endpoints.telegram import mini_app_router_v1 as telegram_mini_app_router_v1
    from .endpoints.subscription import router_v1 as subscription_router_v1
    from .endpoints.subscription import profile_router_v1 as subscription_profile_router_v1
    from ..web.site.router import router_v1 as web_site_router_v1

    routers = [
        account_router_v1,
        profile_router_v1,
        referral_router_v1,
        voucher_router_v1,
        code_router_v1,
        partner_router_v1,
        vpn_router_v1,
        vpn_router_v2,
        vpn_router_v3,
        vpn_router_v4,
        payments_router_v1,
        payments_router_v2,
        payment_methods_router_v1,
        client_config_router_v1,
        discovery_router_v1,
        service_management_router_v1,
        telegram_webhook_router_v1,
        telegram_mini_app_router_v1,
        subscription_router_v1,
        subscription_profile_router_v1,

        well_known_router_v1
    ]
    for router in routers:
        app.include_router(router)

    # Confirmation pages
    app.include_router(web_site_router_v1)


def __setup_tracing(application):
    if not Settings.ENABLE_APM:
        return
    apm = make_apm_client(Settings.ELASTIC_APM)
    application.add_middleware(ElasticAPM, client=apm)
