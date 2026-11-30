"""Spending per category across months: pure functions, no database, no HTTP."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from coffer.analytics.month import MonthSummary
from coffer.core.money import ZERO, quantize

TENTH = Decimal("0.1")


@dataclass(frozen=True)
class CategoryMonth:
    month: str
    expenses: Decimal
    change: Decimal | None  # vs. the previous month of the range; None for the first month
    change_pct: Decimal | None  # None when there is no previous month or it was zero


@dataclass(frozen=True)
class CategoryRow:
    category_name: str
    total: Decimal
    months: list[CategoryMonth]


@dataclass(frozen=True)
class CategoryBreakdown:
    months: list[str]  # oldest first
    total_expenses: Decimal
    categories: list[CategoryRow]  # largest total first


def category_breakdown(summaries: Sequence[MonthSummary]) -> CategoryBreakdown:
    ordered = sorted(summaries, key=lambda s: s.month)
    per_month = [{c.category_name: c.expenses for c in s.by_category} for s in ordered]
    names = {name for m in per_month for name in m}
    rows = []
    for name in names:
        months: list[CategoryMonth] = []
        previous: Decimal | None = None
        for s, amounts in zip(ordered, per_month, strict=True):
            amount = amounts.get(name, ZERO)
            change = None if previous is None else quantize(amount - previous)
            pct = (
                (change * 100 / previous).quantize(TENTH, rounding=ROUND_HALF_UP)
                if change is not None and previous
                else None
            )
            months.append(CategoryMonth(s.month, amount, change, pct))
            previous = amount
        rows.append(CategoryRow(name, quantize(sum((m.expenses for m in months), ZERO)), months))
    rows.sort(key=lambda r: (-r.total, r.category_name))
    return CategoryBreakdown(
        [s.month for s in ordered],
        quantize(sum((s.expenses for s in ordered), ZERO)),
        rows,
    )
