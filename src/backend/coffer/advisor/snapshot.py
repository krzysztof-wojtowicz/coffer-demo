"""The financial snapshot added to the system prompt of every answer."""

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from coffer.advisor.tools import portfolio_view, profile_view
from coffer.analytics.month import CategoryTotal
from coffer.analytics.planning import emergency_fund
from coffer.budget import service as budget
from coffer.portfolio import service as portfolio

TOP_POSITIONS = 10
CUSHION_MONTHS = 3

# The model echoes raw enum values into its Polish answers, so it only ever sees these labels.
HORIZON = {"short": "krótki, do 2 lat", "medium": "średni, 2–5 lat", "long": "długi, ponad 5 lat"}
RISK = {"low": "niska", "medium": "średnia", "high": "wysoka"}
ASSET_CLASS = {
    "stock": "akcje",
    "etf": "ETF",
    "bond": "obligacje",
    "real_estate": "nieruchomości",
    "commodity": "surowce",
    "crypto": "kryptowaluty",
    "cash": "gotówka i lokaty",
}


def _last_full_month(today: dt.date) -> str:
    first = today.replace(day=1) - dt.timedelta(days=1)
    return f"{first.year:04d}-{first.month:02d}"


def _money(value: Decimal | None) -> str:
    return "brak" if value is None else f"{value} PLN"


def _categories(rows: list[CategoryTotal]) -> str:
    return ", ".join(f"{c.category_name} {_money(c.expenses)}" for c in rows)


def _gap(g: dict[str, Any]) -> str:
    line = f"- {ASSET_CLASS[g['asset_class']]}: cel {g['target_pct']}%"
    if g["gap_pp"] is None:
        return line
    return f"{line}, obecnie {g['current_pct']}%, różnica {g['gap_pp']} pp"


def build(db: Session, user_id: int, today: dt.date) -> str:
    lines = [f"Dzisiejsza data: {today.isoformat()}", ""]

    profile = profile_view(db, user_id)
    lines.append("## Profil inwestycyjny")
    if profile is None:
        lines.append("Brak: użytkownik nie ustawił profilu.")
    else:
        classes = ", ".join(ASSET_CLASS[c] for c in profile["preferred_classes"])
        lines.append(
            f"Horyzont: {HORIZON[profile['horizon']]}, tolerancja ryzyka: "
            f"{RISK[profile['risk']]}, preferowane klasy: {classes}"
        )
        target = ", ".join(
            f"{ASSET_CLASS[k]} {v}%" for k, v in profile["target_allocation_pct"].items()
        )
        lines.append(f"Docelowa alokacja: {target}")

    month = _last_full_month(today)
    s = budget.month_summary(db, user_id, month)
    lines += ["", f"## Ostatni pełny miesiąc ({month})"]
    if not s.income and not s.expenses:
        lines.append("Brak transakcji w tym miesiącu.")
    else:
        lines.append(
            f"Przychody: {_money(s.income)}, wydatki: {_money(s.budget_expenses)}, "
            f"nadwyżka: {_money(s.surplus)}"
        )
        spent = [c for c in s.by_category if c.in_budget]
        saved = [c for c in s.by_category if not c.in_budget]
        lines.append(f"Wydatki według kategorii: {_categories(spent) or 'brak'}")
        if saved:
            lines.append(f"Odłożone na oszczędności i inwestycje: {_categories(saved)}")

    result = portfolio.summary(db, user_id, cached_only=True)  # once: net worth reuses it
    nw = budget.net_worth(db, user_id, today, result=result)
    lines += [
        "",
        "## Majątek",
        f"Gotówka: {_money(nw.cash_balance)}, portfel: {_money(nw.portfolio_value)}, "
        f"razem: {_money(nw.net_worth)}",
    ]
    if s.budget_expenses > 0:
        fund = emergency_fund(nw.cash_balance, s.budget_expenses, s.surplus, CUSHION_MONTHS)
        line = (
            f"Poduszka finansowa: gotówka starcza na {fund.months_covered} mies. wydatków z "
            f"{month}. Cel {CUSHION_MONTHS} mies. to {_money(fund.target)}, "
            f"brakuje {_money(fund.missing)}."
        )
        if fund.missing and fund.months_to_target:
            line += f" Odkładając całą nadwyżkę, cel osiągniesz w {fund.months_to_target} mies."
        lines.append(line)

    view = portfolio_view(result, TOP_POSITIONS)
    lines += ["", f"## Portfel (największe pozycje, maks. {TOP_POSITIONS})"]
    if not view["positions"]:
        lines.append("Brak pozycji w portfelu.")
    for p in view["positions"]:
        lines.append(
            f"- {p['name']} ({ASSET_CLASS[p['asset_class']]}): wartość {_money(p['value'])}, "
            f"udział {p['share_pct']}%, zysk {_money(p['gain'])}"
        )
    if view["allocation_gap"]:
        lines.append("Alokacja, obecnie i cel:")
        lines += [_gap(g) for g in view["allocation_gap"]]
    return "\n".join(lines)
