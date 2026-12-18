"""Price statistics over a period: pure functions on closing prices."""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from coffer.core.money import quantize


@dataclass(frozen=True)
class PriceStats:
    first: Decimal
    last: Decimal
    change: Decimal
    change_pct: Decimal | None  # None when the first price is zero
    minimum: Decimal
    maximum: Decimal
    min_date: dt.date
    max_date: dt.date
    points: int


def price_stats(points: Sequence[tuple[dt.date, Decimal]]) -> PriceStats | None:
    """Change, minimum and maximum of closing prices; None for an empty series."""
    if not points:
        return None
    ordered = sorted(points, key=lambda p: p[0])
    first, last = ordered[0][1], ordered[-1][1]
    low = min(ordered, key=lambda p: p[1])
    high = max(ordered, key=lambda p: p[1])
    return PriceStats(
        first=quantize(first),
        last=quantize(last),
        change=quantize(last - first),
        change_pct=quantize((last - first) * 100 / first) if first else None,
        minimum=quantize(low[1]),
        maximum=quantize(high[1]),
        min_date=low[0],
        max_date=high[0],
        points=len(ordered),
    )
