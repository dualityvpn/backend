"""UTC datetimes."""
from calendar import monthrange
from datetime import datetime, timezone


def as_utc(moment: datetime | None) -> datetime | None:
    """``moment`` in UTC: a naive value is taken as UTC, an aware one is converted."""
    if moment is None:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)



def add_months(moment: datetime, months: int) -> datetime:
    """``moment`` ``months`` calendar months later; a day the month lacks becomes its last day (31 Jan + 1 = 28/29 Feb)."""
    month_index = moment.month - 1 + months
    year, month = moment.year + month_index // 12, month_index % 12 + 1
    return moment.replace(year=year, month=month, day=min(moment.day, monthrange(year, month)[1]))
