import json
from typing import Any, Self


class ApplicationError(Exception):

    def __init__(
        self: Self,
        code: int | None = None,
        message: str | None = None,
        data: Any | None = None,
        status: int | None = None,
        inner_exception: Exception | None = None,
        error_source: str | None = None,
        detail: str | None = None,
        propagate: bool = False
    ) -> None:
        if code:
            self.code = code
        if message:
            self.message = message
        if data:
            self.data = data
        if status:
            self.status = status
        if inner_exception:
            self.inner_exception = inner_exception
        if error_source:
            self.error_source = error_source
        self.detail = detail if detail else detail
        if propagate:
            self.propagate = propagate

    code: int = 1
    message: str | None = None
    data: Any | None = None
    status: int = 500
    inner_exception: Exception | None = None
    error_source: str | None = "internal"
    detail: str | None = None
    propagate: bool = False

    def __dict__(self: Self) -> dict[str, Any]:  # type: ignore
        inner_ex: dict | str = ""
        if isinstance(self.inner_exception, ApplicationError):
            inner_ex = self.inner_exception.__dict__()
        else:
            inner_ex = str(self.inner_exception)

        return {
            "name": str(self.__class__.__name__),
            "code": self.code,
            "message": str(self.message),
            "data": str(self.data),
            "inner_exception": inner_ex,
            "error_source": str(self.error_source),
        }

    def __str__(self: Self) -> str:
        str_repr = json.dumps(self.__dict__(), indent=4, ensure_ascii=False)
        return f"{type(self).__name__}({str_repr})"
