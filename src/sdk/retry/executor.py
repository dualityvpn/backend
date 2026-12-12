import logging
from typing import Iterable, Callable, Any, Type, Union, Tuple
from ..usecase.exception import ApplicationError
import asyncio

logger = logging.getLogger("RetryExecutor")


class BaseRetryError(ApplicationError):
    message = "Retry limit exceeded"
    status = 429
    code = 50429


class RetryExecutor:
    max_retries: int
    errors: Iterable[Type[Exception]] = []
    delay: int

    def __init__(
            self,
            max_retries: int,
            errors: Iterable[Type[Exception]],
            delay: Union[int, float] = 0.0,
    ):
        self.max_retries = max_retries
        self.errors = errors or []
        self.delay = delay

    @property
    def _errors(self) -> Tuple[Union[Type[Exception], Type[BaseException]], ...]:
        errs = tuple(self.errors)
        return errs

    async def __call__(self, func: Callable, *args, **kwargs) -> Any:
        call_count = 0
        _err = None

        while call_count < self.max_retries:
            try:
                response = await func(*args, **kwargs)
                return response
            except self._errors as error:
                _err = error
                if self.delay > 0:
                    await asyncio.sleep(self.delay)
                logger.debug(
                    f"Failed to execute func: {func.__name__} "
                    f"will be retried in {self.delay}, current call is: {call_count}",
                    extra=dict(reason_error=type(_err).__name__)
                )
                call_count += 1
        raise BaseRetryError from _err
