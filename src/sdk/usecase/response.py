from typing import Generic, Self, TypeVar, Any, Union

from pydantic import BaseModel, RootModel

from .exception import ApplicationError
from .request import BaseUseCaseRequest  # noqa: TCH001


class BaseUseCaseResponseData(BaseModel):
    pass


class BaseUseCaseResponseRootData(RootModel):
    pass


_T = TypeVar("_T", bound=Union[BaseUseCaseResponseData, BaseUseCaseResponseRootData])


class BaseUseCaseResponse(Generic[_T]):
    value: _T | None
    errors: list

    def __init__(self: Self, value: _T | None = None) -> None:
        self.errors = []
        self.value: _T | None = value

    def add_error(self: Self, error: ApplicationError) -> None:
        self.errors.append(error)

    def has_errors(self: Self) -> bool:
        return len(self.errors) > 0

    def __nonzero__(self: Self) -> bool:
        return not self.has_errors()

    def __iter__(self: Self):  # noqa: ANN204
        yield from self.__dict__.items()

    def get_error(self) -> Exception | None:
        if not self.has_errors():
            return None
        return self.errors[0]

    def raise_for_first_error(self: Self) -> None:
        if not self.has_errors():
            return
        raise self.errors[0]

    def raise_for_error(self: Self) -> None:
        if not self.has_errors():
            return
        if len(self.errors) == 1:
            self.raise_for_first_error()
        raise ExceptionGroup(self.__class__.__name__, self.errors)  # noqa: F821

    def __str__(self: Self) -> str:
        repr_errors = f'[{",".join([str(x) for x in self.errors])}]'
        fields = {str(k): str(v) for k, v in self.__dict__.items() if k != "errors"}
        fields["errors"] = repr_errors
        return f"{type(self).__name__}({str(fields)})"

    def __repr__(self: Self) -> str:
        return str(self)

    __bool__ = __nonzero__

    @classmethod
    def build_from_exception(
        cls: type["BaseUseCaseResponse"],
        exception: Exception | ExceptionGroup | ApplicationError,  # noqa
    ) -> "BaseUseCaseResponse":
        instance: "BaseUseCaseResponse" = cls()

        # ApplicationError
        if isinstance(exception, ApplicationError):
            instance.add_error(exception)
            return instance

        # Base Exception Handling
        if not isinstance(exception, ExceptionGroup):  # noqa
            instance.add_error(
                ApplicationError(message=str(exception), inner_exception=exception),
            )
            return instance

        # Exception Group handling
        for e in exception.exceptions:  # noqa
            if isinstance(e, ApplicationError):
                instance.add_error(e)
                continue
            instance.add_error(ApplicationError(message=str(e), inner_exception=e))
        return instance

    @classmethod
    def build_from_invalid_request(
        cls: type["BaseUseCaseResponse"],
        invalid_request: BaseUseCaseRequest,
    ) -> "BaseUseCaseResponse":
        instance = cls()
        instance.errors.extend(invalid_request.errors)
        return instance
