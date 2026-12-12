from http import HTTPStatus
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from settings import Settings


router_v1 = APIRouter(prefix="/.well-known")


tags_metadata = [
    {
        "name": "Wellknown",
        "description": "3rd party integrations",
    }
]


class AppleAppIds:
    """The app this service's universal links belong to: the push settings already name it."""

    @staticmethod
    def configured() -> list[str]:
        """`<Team ID>.<bundle id>` from the APNS settings, or nothing while they are not set."""
        team: str = (Settings.APNS or {}).get("team_id") or ""
        bundle: str = (Settings.APNS or {}).get("topic") or ""
        return [f"{team}.{bundle}"] if team and bundle else []


@router_v1.get("/apple-app-site-association", tags=["Wellknown"])
async def apple(
) -> JSONResponse:
    app_ids: list[str] = AppleAppIds.configured()
    data = {
        "applinks": {
            "details": [{
                "appIDs": app_ids,
                "components": [{
                    "/": "/universal/*",
                    "comment": "Matches refs URL path"
                }]
            }]
        },
        "webcredentials": {
            "apps": app_ids
        }
    }
    return JSONResponse(status_code=HTTPStatus.OK, content=data)
