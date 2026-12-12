import elasticapm
from fastapi.responses import Response
from typing import Optional, TypeVar, Generic, List, Union
from pydantic import BaseModel, Field


from sdk.usecase import BaseUseCaseResponse, ApplicationError


DataT = TypeVar("DataT", bound=BaseModel)


class APIResponseError(BaseModel):
    code: int = Field(description="Error code")
    title: str = Field(description="Error human readable title")
    id: Optional[str] = Field(description="Traceable unique code id")
    detail: Optional[str] = Field(description="Human readable error detail")
    meta: Optional[dict] = Field(description="Meta info")

    @classmethod
    def from_exception(cls, error: Union[ApplicationError, Exception]) -> "APIResponseError":
        trace: Optional[str] = elasticapm.get_trace_id()
        if isinstance(error, ApplicationError):
            return cls(
                code=error.code,
                title=error.__class__.__name__,
                detail=error.message,
                meta=error.data,
                id=trace
            )
        return cls(
            code=500,
            title=str(error),
            detail=error.__class__.__name__,
            meta=dict(),
            id=trace
        )


class BaseApiResponse(BaseModel):
    class Config:
        @staticmethod
        def json_schema_extra(schema: dict, _):
            props = {}
            for k, v in schema.get('properties', {}).items():
                if not v.get("hidden_from_docs", False):
                    props[k] = v
            schema["properties"] = props

    status: int = Field(description="HTTP response status code", exclude=True, hidden_from_docs=True)
    meta: Optional[dict]


class ErrorApiResponse(BaseApiResponse):
    errors: List[APIResponseError] = Field(description="Error data", example=[
            {
                "code": 40002,
                "title": "1 validation error for Request",
                "id": "a78e17f53eab63e3ff5485e32b8d3003",
                "detail": "1 validation error for Request\nbody -> failure_url\n  field required (type=value_error.missing)",   # noqa
                "meta": {
                    "errors": [
                        {
                            "loc": [
                                "body",
                                "failure_url"
                            ],
                            "msg": "field required",
                            "type": "value_error.missing"
                        }
                    ]
                }
            }
        ]
    )


class APIResponse(BaseApiResponse, Generic[DataT]):
    data: Union[DataT, List[DataT], None] = Field(description="Response data")

    class Config:
        arbitrary_types_allowed = True

    @classmethod
    def from_application_error(cls, errors: List[ApplicationError]) -> "ErrorApiResponse":
        try:
            status = errors[0].status
        except AttributeError:
            status = 500
        return ErrorApiResponse(
            status=status,
            errors=[APIResponseError.from_exception(e) for e in errors],
            meta=None
        )

    @classmethod
    def from_use_case_response(cls, response: BaseUseCaseResponse) -> Union[ErrorApiResponse, "APIResponse"]:
        if not bool(response):
            error_response: ErrorApiResponse = cls.from_application_error(response.errors)
            return error_response

        success_response: "APIResponse" = cls(
            status=200,
            data=response.value,
            meta=None
        )
        return success_response


class RestApiInterface:

    @classmethod
    def make_response(cls, response: BaseUseCaseResponse) -> Response:
        r = APIResponse.from_use_case_response(response)
        trace_id = elasticapm.get_trace_id()
        headers = {
            "Content-Type": "application/json",
        }
        if trace_id:
            headers.update({"X-Trace-ID": elasticapm.get_trace_id()})
        return Response(
            content=r.model_dump_json(by_alias=True),
            status_code=r.status,
            headers=headers
        )

    @classmethod
    def build_from_exception(cls, error: ApplicationError) -> Response:
        r = APIResponse.from_application_error([error])
        return Response(
            content=r.model_dump_json(by_alias=True),
            status_code=r.status,
            headers={
                "Content-Type": "application/json",
            }
        )
