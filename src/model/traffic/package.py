"""The data packages of the backend: what a package is, not how much it gives.

A package is named by a neutral domain name (`PackageID`). The amounts, the free plan's
grants and the store products behind a package come from the product catalogue
(`model.traffic.catalogue`); the string a package is stored and exchanged under comes
from `model.traffic.package_code`.
"""
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum

from model.repr.data import convert_size_readable


class PackageID(Enum):
    """A data package, by its domain name: the name a catalogue product gives as `internalPackageId`."""

    DEFAULT = "DEFAULT"              # the free plan's recurring allowance
    WELCOME = "WELCOME"              # the free plan's grant at sign-up
    CUSTOM = "CUSTOM"                # an amount an operator grants by hand
    GRACE_PERIOD = "GRACE_PERIOD"    # granted by hand from the admin bot

    SMALL = "SMALL"                  # the one-time data packs of the catalogue
    MEDIUM = "MEDIUM"
    LARGE = "LARGE"

    RECURRENT_MEDIUM = "RECURRENT_MEDIUM"    # the packages of the catalogue's subscriptions
    RECURRENT_LARGE = "RECURRENT_LARGE"
    RECCURENT_BASIC = "RECCURENT_BASIC"

    @property
    def is_sold(self) -> bool:
        """Given by a product of the catalogue; the others the backend grants by itself."""
        return self not in BACKEND_PACKAGES


# The packages the backend grants by itself (from the free plan's numbers or by hand).
BACKEND_PACKAGES: frozenset[PackageID] = frozenset({
    PackageID.DEFAULT, PackageID.WELCOME, PackageID.CUSTOM, PackageID.GRACE_PERIOD,
})


class PackageType(Enum):
    CONSUMABLE = "consumable"
    RECURRING = "recurring"


@dataclass(frozen=True)
class DataPackage:
    """
    Attributes:
        id: The package
        type: Consumable (used up once) or recurring (granted again at every reset)
        capacity: Bytes the package gives; None when it gives unlimited traffic: no finite cap is
            stored, so the traffic-limit enforcement path (UserLimit.exceeded) never triggers
        time_to_live: Time until the next reset; None for a package kept until it is used
        fallback_to: The package that follows when this one is used up
    """

    id: PackageID
    type: PackageType
    capacity: int | None
    time_to_live: timedelta | None = None
    fallback_to: PackageID | None = None

    @classmethod
    def td_human(cls, td: timedelta | None) -> str:
        if not td:
            return "Until used"
        t = int(td.total_seconds())
        d, t = divmod(t, 86_400)
        h, t = divmod(t, 3_600)
        m, s = divmod(t, 60)
        return " ".join(
            f"{v}{u}" for v, u in ((d, "d"), (h, "h"), (m, "m"), (s, "s"))
            if v
        )

    def readable(self) -> str:
        size_repr = "Unlimited" if self.capacity is None else convert_size_readable(self.capacity)
        return (f"{size_repr}|{self.type.name}\n"
                f"{self.id.name}\n"
                f"ttl: {self.td_human(self.time_to_live)}")

    def is_unlimited(self) -> bool:
        return self.capacity is None

    def should_fallback(self) -> bool:
        return self.fallback_to is not None

    def is_recurrent(self) -> bool:
        return all((
            self.time_to_live is not None,
            self.type == PackageType.RECURRING
        ))

    def is_consumable(self) -> bool:
        return self.type == PackageType.CONSUMABLE

    @property
    def size(self) -> int:
        """Bytes the package gives. An unlimited package is never applied as a limit, so it has none."""
        if self.capacity is None:
            raise ValueError(f"package {self.id.name} gives unlimited traffic: it has no size")
        return self.capacity

    @property
    def default_time_to_live(self) -> timedelta:
        """
        Default fallback timedelta for the package.
        This is used when the package is not recurrent.
        """
        return timedelta(days=30)
