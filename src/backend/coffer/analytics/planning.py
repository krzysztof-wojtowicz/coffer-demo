"""Savings planning: pure functions, no database, no HTTP."""

from dataclasses import dataclass
from decimal import Decimal

from coffer.core.money import ZERO, quantize


@dataclass(frozen=True)
class SavingsPlan:
    monthly: Decimal
    months: int
    goal: Decimal
    start_amount: Decimal
    total_contributions: Decimal  # start amount plus all monthly payments
    interest: Decimal  # goal minus contributions (0 without interest)


def savings_plan(
    goal: Decimal,
    months: int,
    annual_rate_pct: Decimal | None = None,
    start_amount: Decimal = ZERO,
) -> SavingsPlan:
    """Monthly payment (made at the end of each month) that reaches `goal` after `months`."""
    if months < 1:
        raise ValueError("Liczba miesięcy musi być dodatnia")
    if goal <= 0 or start_amount < 0:
        raise ValueError("Cel musi być dodatni, a kwota startowa nieujemna")
    rate = (annual_rate_pct or Decimal(0)) / 1200
    if rate == 0:
        needed = goal - start_amount
        monthly = needed / months
    else:
        growth = (1 + rate) ** months
        needed = goal - start_amount * growth
        monthly = needed * rate / (growth - 1)
    monthly = max(quantize(monthly), ZERO)
    contributions = quantize(start_amount + monthly * months)
    return SavingsPlan(
        monthly,
        months,
        quantize(goal),
        quantize(start_amount),
        contributions,
        max(quantize(goal - contributions), ZERO) if rate else ZERO,
    )
