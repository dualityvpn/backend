from typing import Self
from pydantic import BaseModel


class BaseUseCaseRequest(BaseModel):
    errors: list = []

    def add_error(self: Self, error: Exception) -> None:
        self.errors.append(error)

    def has_errors(self: Self) -> bool:
        return len(self.errors) > 0

    def __nonzero__(self: Self) -> bool:
        return not self.has_errors()

    def __iter__(self: Self):  # noqa
        yield from self.__dict__.items()

    def __str__(self: Self) -> str:
        repr_errors = f'[{",".join([str(x) for x in self.errors])}]'
        fields = {str(k): str(v) for k, v in self.__dict__.items() if k != "errors"}
        fields["errors"] = repr_errors
        return f"{type(self).__name__}({str(fields)})"

    def __repr__(self: Self) -> str:
        return str(self)

    __bool__ = __nonzero__
