"""The financial snapshot added to the system prompt of every answer."""

import datetime as dt
from decimal import Decimal

from sqlalchemy.orm import Session

from coffer.advisor.tools import portfolio_view, profile_view
from coffer.budget import service as budget
from coffer.portfolio import service as portfolio

TOP_POSITIONS = 10


def _last_full_month(today: dt.date) -> str:
    first = today.replace(day=1) - dt.timedelta(days=1)
    return f"{first.year:04d}-{first.month:02d}"


def _money(value: Decimal | None) -> str:
    return "brak" if value is None else f"{value} PLN"


def build(db: Session, user_id: int, today: dt.date) -> str:
    lines = [f"Dzisiejsza data: {today.isoformat()}", ""]

    profile = profile_view(db, user_id)
    lines.append("## Profil inwestycyjny")
    if profile is None:
        lines.append("Brak: użytkownik nie ustawił profilu.")
    else:
        lines.append(
            f"Horyzont: {profile['horizon']}, ryzyko: {profile['risk']}, "
            f"preferowane klasy: {', '.join(profile['preferred_classes'])}"
        )
        target = ", ".join(f"{k} {v}%" for k, v in profile["target_allocation_pct"].items())
        lines.append(f"Docelowa alokacja: {target}")

    month = _last_full_month(today)
    s = budget.month_summary(db, user_id, month)
    lines += ["", f"## Ostatni pełny miesiąc ({month})"]
    if not s.income and not s.expenses:
        lines.append("Brak transakcji w tym miesiącu.")
    else:
        lines.append(
            f"Przychody: {_money(s.income)}, wydatki: {_money(s.expenses)}, "
            f"nadwyżka: {_money(s.surplus)}"
        )
        top = ", ".join(f"{c.category_name} {_money(c.expenses)}" for c in s.by_category[:5])
        lines.append(f"Największe kategorie wydatków: {top}")

    result = portfolio.summary(db, user_id, cached_only=True)  # once: net worth reuses it
    nw = budget.net_worth(db, user_id, today, result=result)
    lines += [
        "",
        "## Majątek",
        f"Gotówka: {_money(nw.cash_balance)}, portfel: {_money(nw.portfolio_value)}, "
        f"razem: {_money(nw.net_worth)}",
    ]

    view = portfolio_view(result, TOP_POSITIONS)
    lines += ["", f"## Portfel (największe pozycje, maks. {TOP_POSITIONS})"]
    if not view["positions"]:
        lines.append("Brak pozycji w portfelu.")
    for p in view["positions"]:
        lines.append(
            f"- {p['name']} ({p['asset_class']}): wartość {_money(p['value'])}, "
            f"udział {p['share_pct']}%, zysk {_money(p['gain'])}"
        )
    if view["allocation_gap"]:
        gaps = ", ".join(
            f"{g['asset_class']} {g['current_pct']}% (cel {g['target_pct']}%)"
            for g in view["allocation_gap"]
        )
        lines.append(f"Alokacja względem celu: {gaps}")
    return "\n".join(lines)
