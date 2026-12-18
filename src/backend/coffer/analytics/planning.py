"""Savings planning: pure functions, no database, no HTTP."""

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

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


@dataclass(frozen=True)
class EmergencyFund:
    target: Decimal
    missing: Decimal
    months_covered: Decimal | None  # None when there are no monthly expenses to cover
    months_to_target: int | None  # at `monthly_saving`; None when it is not positive


def emergency_fund(
    cash: Decimal, monthly_expenses: Decimal, monthly_saving: Decimal, months: int = 3
) -> EmergencyFund:
    """How far `cash` goes towards a cushion of `months` months of expenses."""
    target = quantize(monthly_expenses * months)
    missing = max(quantize(target - cash), ZERO)
    covered = (
        (cash / monthly_expenses).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if monthly_expenses > 0
        else None
    )
    to_target = (
        int((missing / monthly_saving).to_integral_value(rounding=ROUND_CEILING))
        if monthly_saving > 0
        else None
    )
    return EmergencyFund(target, missing, covered, to_target)
