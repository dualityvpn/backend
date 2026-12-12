import logging
from typing import Annotated
import secrets
import uuid
import time
from fastapi import APIRouter, Response, Depends, Request, HTTPException, status
from fastapi.responses import JSONResponse
from sdk.storage import get_db_gateway
from adapters.adapty.event import EventModel
from model.traffic.package_code import package_code
from usecases.api.subscription.adapty.process import ProcessAdaptyEventRequest, ProcessAdaptyEventUseCase
from usecases.api.subscription.adapty_v2 import ProcessAdaptyEventV2Request, ProcessAdaptyEventV2UseCase

from settings import Settings
from application.setup.secrets import is_set
from fastapi.security import HTTPBasic, HTTPBasicCredentials

logger = logging.getLogger(__name__)


router_v1 = APIRouter(prefix="/v1/payment")
router_v2 = APIRouter(prefix="/v2/payment")
security = HTTPBasic()

def validate_auth(
    credentials: Annotated[HTTPBasicCredentials, Depends(security)],
):
    current_username_bytes = credentials.username.encode("utf8")
    correct_username_bytes = Settings.ADAPTY["username"].encode("utf8")
    is_correct_username = secrets.compare_digest(
        current_username_bytes, correct_username_bytes
    )
    current_password_bytes = credentials.password.encode("utf8")
    correct_password_bytes = Settings.ADAPTY["password"].encode("utf8")
    is_correct_password = secrets.compare_digest(
        current_password_bytes, correct_password_bytes
    )
    # An unset pair matches nothing: empty credentials must never pass as Adapty.
    is_configured = is_set(Settings.ADAPTY.get("username")) and is_set(Settings.ADAPTY.get("password"))
    if not (is_configured and is_correct_username and is_correct_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials


tags_metadata = [
    {
        "name": "Payments",
        "description": "Payments and event hooks methods",
    }
]


@router_v1.post("/event/adapty", tags=["Payments"])
async def adapty_web_hook_processor(
        request: Request,
        credentials: HTTPBasicCredentials = Depends(validate_auth),     # noqa
) -> Response:
    try:
        # TODO
        #   implement after getting some sample events
        data = await request.json()
        if isMount := data.get("adapty_check"):
            return JSONResponse(content={"adapty_check_response": isMount})

        db = get_db_gateway(**Settings.MONGO_DATABASE)

        is_processed: bool = True
        error: str | None = None
        try:
            event = EventModel.model_validate(data)
            request = ProcessAdaptyEventRequest(event=event)
            response = await ProcessAdaptyEventUseCase().execute(request)
            response.raise_for_error()
        except Exception as e:
            is_processed = False
            error = str(e)

        data["is_processed"] = is_processed
        data["error"] = str(error)
        await db["adaptyEvents"].insert_one(data)

    except Exception as e:   # noqa
        logger.error("UNABLE TO PROCESS ADAPTY NOTIFICATION (%s)", type(e).__name__)
    return JSONResponse(content={"processed": True})


@router_v2.post("/event/adapty", tags=["Payments"])
async def adapty_v2_web_hook_processor(
        request: Request,
        credentials: HTTPBasicCredentials = Depends(validate_auth),     # noqa
) -> Response:
    """
    Enhanced Adapty webhook processor v2 with improved error handling and validation.
    """
    processing_start_time = None
    correlation_id = None
    
    try:
        data = await request.json()
        
        # Handle Adapty verification request
        if isMount := data == dict():
            return JSONResponse(content={"adapty_check_response": isMount}, status_code=200)

        db = get_db_gateway(**Settings.MONGO_DATABASE)

        error: str | None = None
        try:
            # Parse event
            event = EventModel.model_validate(data)
            
            # Generate correlation ID for tracking
            correlation_id = str(uuid.uuid4())
            
            # Create v2 request with correlation tracking
            v2_request = ProcessAdaptyEventV2Request(
                event=event,
                correlation_id=correlation_id
            )
            
            # Process with v2 use case
            processing_start_time = time.time()
            
            response = await ProcessAdaptyEventV2UseCase().execute(v2_request)
            response.raise_for_error()
            
            # Extract response data
            response_data = {
                "success": response.value.success,
                "event_id": response.value.event_id,
                "user_id": response.value.user_id,
                "event_type": response.value.event_type,
                "action_taken": response.value.action_taken,
                "processing_time_ms": response.value.processing_time_ms,
                "warnings": response.value.warnings or [],
                "metadata": response.value.metadata or {}
            }
            
            # Include tier change information if available
            if response.value.user_tier_before and response.value.user_tier_after:
                response_data["tier_change"] = {
                    "before": response.value.user_tier_before.name,
                    "after": response.value.user_tier_after.name,
                    "expires_at": response.value.tier_expires_at.isoformat() if response.value.tier_expires_at else None
                }
            
            # Include package information if available
            if response.value.package_added:
                response_data["package_change"] = {
                    "package_id": package_code(response.value.package_added),
                    "as_new": response.value.package_as_new,
                    "previous_limit": response.value.previous_limit,
                    "new_limit": response.value.new_limit
                }
            
            is_processed = response.value.success
            
        except Exception as e:
            is_processed = False
            error = str(e)
            
            # Create basic response data for errors
            response_data = {
                "success": False,
                "error": error,
                "correlation_id": correlation_id,
                "processing_time_ms": (time.time() - processing_start_time) * 1000 if processing_start_time else None
            }

        # Enhanced storage with v2 metadata
        storage_data = data.copy()
        storage_data.update({
            "is_processed": is_processed,
            "error": error,
            "processor_version": "v2",
            "correlation_id": correlation_id,
            "response_data": response_data,
            "processed_at": {"$date": {"$numberLong": str(int(time.time() * 1000))}}
        })
        
        await db["adaptyEvents"].insert_one(storage_data)
        
        # Return enhanced response
        return JSONResponse(
            content={
                "processed": is_processed,
                "correlation_id": correlation_id,
                **response_data
            },
            status_code=200 if is_processed else 422
        )

    except Exception as e:
        logger.error("UNABLE TO PROCESS ADAPTY V2 NOTIFICATION (%s)", type(e).__name__)
        
        # Return error response with correlation tracking
        error_response = {
            "processed": False,
            "error": str(e),
            "correlation_id": correlation_id,
            "processor_version": "v2"
        }
        
        if processing_start_time:
            error_response["processing_time_ms"] = (time.time() - processing_start_time) * 1000
        
        return JSONResponse(
            content=error_response,
            status_code=500
        )

# Export both routers for application registration
__all__ = ["router_v1", "router_v2"]
