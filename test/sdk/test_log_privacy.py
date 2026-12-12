"""
Logs hold no personal data (docs/CODESTYLE.md).

Every logging call and every `alert(...)` call in `src/` is read as source text and
checked against the names of the fields that must not reach a log: an e-mail
address, a client address, a network name, a Telegram id, a device token, a
credential, a request body. Nothing here runs the code.
"""
import ast
from pathlib import Path

import pytest

SOURCE_ROOT: Path = Path(__file__).resolve().parents[2] / "src"

LOG_METHODS: frozenset[str] = frozenset({"debug", "info", "warning", "error", "exception", "critical"})

# Names that, as a variable or an attribute inside a log call, put personal data into the line.
FORBIDDEN_NAMES: frozenset[str] = frozenset({
    "email", "new_email", "recipients",
    "ip", "ip_address", "client_ip", "isp",
    "telegram_id", "chat_id", "username", "first_name", "last_name",
    "device_id", "device_token", "fingerprint",
    "password", "signature", "access_token", "refresh_token", "init_data",
    "raw_payload", "body", "function_args", "function_kwargs",
})


class LogCall:
    """One logging or alert call in a source file."""

    def __init__(self, path: Path, node: ast.Call):
        self.path: Path = path
        self.node: ast.Call = node

    @property
    def place(self) -> str:
        return f"{self.path.relative_to(SOURCE_ROOT)}:{self.node.lineno}"

    def forbidden_names(self) -> set[str]:
        """The forbidden names among the call's arguments (not in the string literals)."""
        found: set[str] = set()
        arguments: list[ast.AST] = [*self.node.args, *self.node.keywords]
        for argument in arguments:
            if isinstance(argument, ast.keyword) and argument.arg in FORBIDDEN_NAMES:
                found.add(argument.arg)
            for inner in ast.walk(argument):
                if isinstance(inner, ast.Name) and inner.id in FORBIDDEN_NAMES:
                    found.add(inner.id)
                if isinstance(inner, ast.Attribute) and inner.attr in FORBIDDEN_NAMES:
                    found.add(inner.attr)
                if isinstance(inner, ast.Dict):
                    found.update(
                        key.value for key in inner.keys
                        if isinstance(key, ast.Constant) and key.value in FORBIDDEN_NAMES
                    )
        return found


class LogCalls:
    """The logging and alert calls of the source tree."""

    @staticmethod
    def is_log_call(node: ast.Call) -> bool:
        function: ast.expr = node.func
        if isinstance(function, ast.Name):
            return function.id == "alert"
        if not isinstance(function, ast.Attribute) or function.attr not in LOG_METHODS:
            return False
        target: ast.expr = function.value
        name: str = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        return name.lstrip("_") in {"logger", "log", "logging"}

    @classmethod
    def all(cls) -> list[LogCall]:
        calls: list[LogCall] = []
        for path in sorted(SOURCE_ROOT.rglob("*.py")):
            tree: ast.Module = ast.parse(path.read_text(encoding="utf-8"))
            calls.extend(
                LogCall(path, node) for node in ast.walk(tree)
                if isinstance(node, ast.Call) and cls.is_log_call(node)
            )
        return calls


def test_the_source_tree_has_logging_calls_to_check() -> None:
    assert len(LogCalls.all()) > 100


def test_no_logging_call_names_personal_data() -> None:
    offenders: list[str] = [
        f"{call.place}: {', '.join(sorted(names))}"
        for call in LogCalls.all()
        if (names := call.forbidden_names())
    ]
    assert not offenders, "personal data in a log call:\n" + "\n".join(offenders)


def test_nothing_is_printed() -> None:
    printed: list[str] = []
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        tree: ast.Module = ast.parse(path.read_text(encoding="utf-8"))
        printed.extend(
            f"{path.relative_to(SOURCE_ROOT)}:{node.lineno}" for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print"
        )
    assert not printed, "print() bypasses the logging rules:\n" + "\n".join(printed)


@pytest.mark.parametrize("source, names", [
    ('logger.info("x %s", user.email)', {"email"}),
    ('self.logger.info(f"ip: {request.location.ip_address}")', {"ip_address"}),
    ('logger.info("x", extra={"isp": value})', {"isp"}),
    ('alert(logger, "M", "text", telegram_id=payment.telegram_id)', {"telegram_id"}),
    ('logger.info("the email was sent to user %s", user.uuid)', set()),
])
def test_the_check_reads_arguments_not_message_text(source: str, names: set[str]) -> None:
    node: ast.Call = ast.parse(source).body[0].value  # type: ignore[attr-defined]
    assert LogCalls.is_log_call(node)
    assert LogCall(SOURCE_ROOT / "example.py", node).forbidden_names() == names
