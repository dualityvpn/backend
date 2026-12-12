import logging
from datetime import datetime
from typing import Any, Self
import functools
import ujson
from pydantic import BaseModel, ValidationError
from .exception import ApplicationError
from .request import BaseUseCaseRequest  # noqa: TCH001
from .response import BaseUseCaseResponse


# TODO REMOVE MOCK
def mask(*args, **kwargs) -> Any:
    return kwargs["data_to_mask"]


class BaseUseCase:
    __DEFAULT_DENY_FIELDS: dict = {}
    DENY_FIELDS: dict = {}
    _logger: logging.Logger | None = None
    LOG_EXECUTE = False

    @functools.cached_property
    def logger(self) -> logging.Logger:
        if self._logger is None:
            self._logger = logging.getLogger(f"use_case.{self.__class__.__name__}")
        return self._logger

    async def execute(self: Self, request: BaseUseCaseRequest) -> BaseUseCaseResponse:
        time_start = datetime.utcnow().timestamp()
        message = ""

        if not bool(request):
            response = BaseUseCaseResponse.build_from_invalid_request(request)
            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=message,
                level=logging.DEBUG,
            )
            return response

        try:
            response = await self.__execute__(request)
            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=message,
                level=logging.DEBUG,
            )
            return response
        except ApplicationError as error:
            response = BaseUseCaseResponse.build_from_exception(error)
            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=error.message or "",
                level=logging.INFO if not error.propagate else logging.ERROR,
                exception=error,
            )
            return response
        except ValidationError as error:
            response = BaseUseCaseResponse.build_from_exception(error)
            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=message,
                level=logging.INFO,
                exception=error,
            )
            return response
        except ExceptionGroup as group:  # noqa: F821
            response = BaseUseCaseResponse.build_from_exception(group)
            app_error_group, base_error_group = group.split(lambda e: isinstance(e, ApplicationError))

            message = ""
            if base_error_group:
                message += f"Unhandled use_case errors in group: {str(base_error_group)} "
            if app_error_group:
                message += str(app_error_group)

            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=message,
                level=logging.ERROR if base_error_group else logging.INFO,
                exception=group,
            )
            return response
        except Exception as error:
            response = BaseUseCaseResponse.build_from_exception(error)
            self.log_execute(
                request,
                response,
                time_start=time_start,
                message=f"Unhandled use_case error:{str(error)}",
                level=logging.ERROR,
                exception=error,
            )
            return response

    def log_execute(
        self: Self,
        request: "BaseUseCaseRequest",
        response: "BaseUseCaseResponse",
        time_start: float,
        message: str = "",
        level: int = logging.DEBUG,
        exception: Exception | None = None,
    ) -> None:
        if not self.LOG_EXECUTE:
            return

        event_time = int(datetime.utcnow().timestamp())
        use_case_name = f"{type(self).__name__}"
        log_record: dict[str, Any] = {
            "event_timestamp": event_time,
            "use_case": use_case_name,
            "duration": event_time - time_start,
            "request": ujson.dumps(
                mask(
                    request.model_dump(mode="json"),
                    data_to_mask=dict(**self.__DEFAULT_DENY_FIELDS, **self.DENY_FIELDS),
                ),
            ),
            "response": {},
        }
        if isinstance(response.value, BaseModel):
            log_record["response"].update(
                {
                    "value": ujson.dumps(
                        mask(
                            response.value.model_dump(mode="json"),
                            data_to_mask=dict(**self.__DEFAULT_DENY_FIELDS, **self.DENY_FIELDS),
                        ),
                    ),
                },
            )
        elif isinstance(response.value, list):
            log_record["response"].update(
                {
                    "value": ujson.dumps(
                        [
                            mask(
                                item.model_dump(mode="json"),
                                data_to_mask=dict(**self.__DEFAULT_DENY_FIELDS, **self.DENY_FIELDS),
                            )
                            for item in response.value
                        ],
                    ),
                },
            )
        else:
            log_record["response"].update(
                {
                    "errors": [{"code": error.code, "msg": error.message} for error in response.errors],
                },
            )
        if not message and level in (logging.DEBUG, logging.INFO, logging.WARNING):
            message = f"{use_case_name} execution"

        _kwargs: dict[str, Any] = {
            "extra": log_record,
        }
        if exception:
            _kwargs["exc_info"] = exception
        self.logger.log(level, message, **_kwargs)

    async def __execute__(
        self: Self,
        request: BaseUseCaseRequest,
    ) -> BaseUseCaseResponse:
        raise NotImplementedError

    def __iter__(self: Self):  # noqa
        yield from self.__dict__.items()
