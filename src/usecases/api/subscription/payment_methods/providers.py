"""Who takes the payments of a payment method of the catalogue: a provider an installed package registers."""
import logging
from collections.abc import Callable
from importlib.metadata import EntryPoint, entry_points
from typing import ClassVar

from pydantic import BaseModel

from settings import Settings

from .protocol import PaymentProvider

logger = logging.getLogger(__name__)

# The entry point group a provider package registers under; the entry point's name is the provider's name.
PROVIDERS_GROUP = "duality.payments"

# What an entry point of PROVIDERS_GROUP loads: makes the provider of a method from the method id and the
# provider's own settings (the method's PaymentMethodBinding.settings).
ProviderFactory = Callable[[str, dict[str, str]], PaymentProvider]


class PaymentMethodBinding(BaseModel):
    """One entry of Settings.PAYMENT_METHODS: the provider that takes a method's payments, and its settings."""
    provider: str
    settings: dict[str, str] = {}


class PaymentProviders:
    """
    The providers of the methods Settings.PAYMENT_METHODS binds, by method id. A method is paid with only when its
    provider is installed (an entry point of PROVIDERS_GROUP) and bound to it with its settings; otherwise it is
    shown and cannot be paid with. Read once per process.
    """

    _installed: ClassVar[dict[str, PaymentProvider] | None] = None

    @classmethod
    def of(cls, method_id: str) -> PaymentProvider | None:
        if cls._installed is None:
            cls._installed = cls.load()
        return cls._installed.get(method_id)

    @classmethod
    def load(cls) -> dict[str, PaymentProvider]:
        factories: dict[str, EntryPoint] = {entry_point.name: entry_point
                                            for entry_point in entry_points(group=PROVIDERS_GROUP)}
        installed: dict[str, PaymentProvider] = {}
        for method_id, document in (Settings.PAYMENT_METHODS or {}).items():
            provider = cls.make(method_id, document, factories)
            if provider is not None:
                installed[method_id] = provider
        return installed

    @staticmethod
    def make(method_id: str, document: dict, factories: dict[str, EntryPoint]) -> PaymentProvider | None:
        """The provider ``document`` binds the method to; None, logged, when it cannot be made."""
        try:
            binding = PaymentMethodBinding.model_validate(document)
        except ValueError as e:
            logger.error("payment method %s: its PAYMENT_METHODS entry is not readable (%s)", method_id,
                         type(e).__name__)
            return None
        entry_point: EntryPoint | None = factories.get(binding.provider)
        if entry_point is None:
            logger.error("payment method %s: provider %s is not installed", method_id, binding.provider)
            return None
        try:
            factory: ProviderFactory = entry_point.load()
            return factory(method_id, binding.settings)
        except Exception as e:  # noqa
            # A provider that does not load leaves its method unavailable; the service runs on. Only the type of the
            # error is logged: a message may quote the settings.
            logger.error("payment method %s: provider %s not loaded (%s)", method_id, binding.provider,
                         type(e).__name__)
            return None
