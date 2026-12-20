"""The tool registry and the built-in read-only tools.

Every tool opens its own short DB session and filters by `ctx.user_id`. Money in results is a
decimal string computed by `coffer.analytics`; the currency is stated once per result.
"""

import datetime as dt
import itertools
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Annotated, Any

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from coffer.advisor import sandbox
from coffer.analytics.calc import evaluate
from coffer.analytics.planning import savings_plan
from coffer.analytics.spending import category_breakdown
from coffer.budget import service as budget
from coffer.core.months import MonthStr, parse_month
from coffer.knowledge import service as knowledge
from coffer.market import service as market
from coffer.portfolio import service as portfolio
from coffer.profile import service as profile_service
from coffer.transactions import service as transactions

MAX_RESULT_CHARS = 8000
CURRENCY = "PLN"
MAX_RANGE_MONTHS = 36
PNG_KEY = "_png"  # a tool puts chart bytes under this key; `call` moves them to ToolOutcome.png
SANDBOX_TX_MONTHS = 36
SANDBOX_SUMMARY_MONTHS = 24


@dataclass(frozen=True)
class ToolContext:
    user_id: int
    today: dt.date
    session_factory: sessionmaker[Session]
    # Passage numbers of `search_law` continue across calls, so a cited [n] is unambiguous.
    passage_numbers: Iterator[int] = field(default_factory=lambda: itertools.count(1))


class ToolError(Exception):
    """A failure the model should see (the text goes into the error result)."""


@dataclass(frozen=True)
class Tool:
    name: str
    label_pl: str
    description: str
    params: type[BaseModel]
    run: Callable[[ToolContext, Any], dict[str, Any]]
    source: str = "builtin"
    network: bool = False  # reaches the internet: the privacy guard checks its arguments
    json_schema: dict[str, Any] | None = None  # MCP tools bring their own schema
    specialist: str | None = None  # a delegation: the loop runs this specialist, not `run`

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.json_schema or self.params.model_json_schema(),
            },
        }


@dataclass(frozen=True)
class ToolOutcome:
    status: str  # "ok" | "error" | "blocked"
    result: dict[str, Any]
    duration_ms: int
    full: dict[str, Any] | None = None  # the uncut ok result: the privacy taint reads this one
    png: bytes | None = None  # a chart: stored beside the call, never shown to the model


class _NoParams(BaseModel):
    pass


class _MonthParams(BaseModel):
    month: MonthStr = Field(description="Miesiąc w formacie RRRR-MM, np. 2026-10")


class _RangeParams(BaseModel):
    from_month: MonthStr = Field(description="Pierwszy miesiąc, RRRR-MM")
    to_month: MonthStr = Field(description="Ostatni miesiąc, RRRR-MM")


class _SearchParams(BaseModel):
    text: str | None = Field(None, description="Fragment opisu transakcji")
    category: str | None = Field(None, description="Dokładna nazwa kategorii")
    date_from: dt.date | None = Field(None, description="Od daty (RRRR-MM-DD)")
    date_to: dt.date | None = Field(None, description="Do daty włącznie (RRRR-MM-DD)")
    limit: int = Field(20, ge=1, le=50)


class _QuoteParams(BaseModel):
    symbol: str = Field(description="Symbol giełdowy, np. AAPL lub PKO.WA")


class _CalcParams(BaseModel):
    expression: str = Field(description="Wyrażenie, np. 12500 * 0.19; dozwolone + - * / ** ( ) %")


class _PlanParams(BaseModel):
    goal: Annotated[Decimal, Field(gt=0, lt=Decimal(10) ** 12)] = Field(description="Cel w PLN")
    months: int = Field(ge=1, le=600, description="Liczba miesięcy")
    annual_rate_pct: Annotated[Decimal, Field(ge=0, le=100)] | None = Field(
        None, description="Roczne oprocentowanie w procentach (opcjonalnie)"
    )
    start_amount: Annotated[Decimal, Field(ge=0, lt=Decimal(10) ** 12)] = Field(
        Decimal(0), description="Kwota, którą już masz, w PLN"
    )


def _category(c: Any) -> dict[str, Any]:
    return {"category": c.category_name, "expenses": c.expenses, "in_budget": c.in_budget}


def _month_summary(ctx: ToolContext, p: _MonthParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        s = budget.month_summary(db, ctx.user_id, p.month)
    return {
        "currency": CURRENCY,
        "month": s.month,
        "income": s.income,
        "expenses": s.expenses,
        "expenses_in_budget": s.budget_expenses,
        "balance": s.balance,
        "surplus": s.surplus,
        "expenses_by_category": [_category(c) for c in s.by_category],
    }


def _spending(ctx: ToolContext, p: _RangeParams) -> dict[str, Any]:
    start, _ = parse_month(p.from_month)
    end, _ = parse_month(p.to_month)
    count = (end.year - start.year) * 12 + end.month - start.month + 1
    if count < 1:
        raise ToolError("from_month musi być nie późniejszy niż to_month")
    if count > MAX_RANGE_MONTHS:
        raise ToolError(f"Zakres może mieć co najwyżej {MAX_RANGE_MONTHS} miesięcy")
    with ctx.session_factory() as db:
        summaries = budget.month_summaries(db, ctx.user_id, p.to_month, count)
    b = category_breakdown(summaries)
    return {
        "currency": CURRENCY,
        "months": b.months,
        "months_with_transactions": sorted(m.month for m in summaries if m.income or m.expenses),
        "total_expenses": b.total_expenses,
        "categories": [
            {
                "category": r.category_name,
                "in_budget": r.in_budget,
                "total": r.total,
                "by_month": [
                    {
                        "month": m.month,
                        "expenses": m.expenses,
                        "change_vs_previous_month": m.change,
                        "change_pct": m.change_pct,
                    }
                    for m in r.months
                ],
            }
            for r in b.categories
        ],
    }


def _search(ctx: ToolContext, p: _SearchParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        rows = transactions.search(
            db, ctx.user_id, p.text, p.category, p.date_from, p.date_to, p.limit
        )
    return {
        "currency": CURRENCY,
        "count": len(rows),
        "transactions": [
            {
                "date": r.date,
                "amount": r.amount,
                "description": r.description,
                "category": r.category_name,
            }
            for r in rows
        ],
    }


def portfolio_view(result: portfolio.SummaryResult, limit: int | None = None) -> dict[str, Any]:
    """Positions with the gap from the target allocation (also used by the snapshot)."""
    s = result.summary
    positions = sorted(s.positions, key=lambda p: p.value if p.value is not None else Decimal(-1))
    positions.reverse()
    return {
        "currency": CURRENCY,
        "note": "Wyceny z zapisanych notowań (bez pobierania z internetu). Pozycja z "
        "priced_from_market=false nie ma notowania i jest wyceniona wg wartości ręcznej "
        "lub kosztu zakupu.",
        "total_value": s.total_value,
        "total_gain": s.total_gain,
        "total_gain_pct": s.total_gain_pct,
        "positions": [
            {
                "name": p.name,
                "symbol": p.symbol,
                "asset_class": p.asset_class,
                "quantity": p.quantity,
                "value": p.value,
                "priced_from_market": all(lot.value_source == "market" for lot in p.lots),
                "share_pct": p.share_pct,
                "gain": p.gain,
                "gain_pct": p.gain_pct,
            }
            for p in positions[:limit]
        ],
        "allocation_gap": None
        if result.target is None
        else [
            {
                "asset_class": g.asset_class,
                "current_pct": g.current_pct,
                "target_pct": g.target_pct,
                "gap_pp": g.gap_pp,
            }
            for g in result.target.classes
        ],
    }


def _portfolio(ctx: ToolContext, _p: _NoParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        return portfolio_view(portfolio.summary(db, ctx.user_id, cached_only=True))


def _insights(ctx: ToolContext, _p: _NoParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        r = portfolio.insights(db, ctx.user_id, cached_only=True)
    effect = r.currency_effect
    return {
        "currency": CURRENCY,
        "empty": r.empty,
        "prices_as_of": r.prices_as_of,
        "fund_data_as_of": r.fund_data_as_of,
        "currency_effect": {
            "price_part": effect.price_part,
            "currency_part": effect.currency_part,
            "total_gain": effect.total_gain,
            "positions": [asdict(p) for p in effect.positions],
            "undated_value": effect.undated_value,
            "lots_without_rate": len(effect.no_rate_holding_ids),
        },
        "currency_exposure": [
            {"currency": c.name, "share_pct": c.share_pct} for c in r.currency_exposure
        ],
        "market_exposure": {
            "dominant": r.market_exposure.dominant,
            "estimate_as_of": r.market_exposure.as_of,
            "countries": [
                {"country": c.name, "share_pct": c.share_pct, "estimate": c.estimated}
                for c in r.market_exposure.countries
            ],
        },
        "look_through": {
            "companies": [
                {"name": c.name, "weight_pct": c.weight_pct, "through_funds": c.fund_count}
                for c in r.look_through.companies[:10]
            ],
            "sectors": [asdict(s) for s in r.look_through.sectors[:8]],
            "other_in_funds_pct": r.look_through.other_in_funds_pct,
            "funds_without_data": r.look_through.no_data,
            "funds_without_data_pct": r.look_through.no_data_pct,
            "other_assets_pct": r.look_through.other_assets_pct,
        },
    }


def profile_view(db: Session, user_id: int) -> dict[str, Any] | None:
    profile = profile_service.get(db, user_id)
    if profile is None:
        return None
    return {
        "horizon": profile.horizon,
        "risk": profile.risk,
        "preferred_classes": profile.preferred_classes,
        "target_allocation_pct": {
            t.asset_class: t.share_pct for t in profile_service.target(profile)
        },
    }


def _profile(ctx: ToolContext, _p: _NoParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        view = profile_view(db, ctx.user_id)
    return {"profile": view, "note": None if view else "Użytkownik nie ustawił profilu."}


def _quote(ctx: ToolContext, p: _QuoteParams) -> dict[str, Any]:
    with ctx.session_factory() as db:
        quotes = market.stored_quotes(db, [p.symbol])
    if not quotes:
        raise ToolError("Brak notowania tego symbolu w pamięci podręcznej")
    q = next(iter(quotes.values()))
    return {
        "symbol": q.symbol,
        "price": q.price,
        "currency": q.currency,
        "change_pct": q.change_pct,
        "as_of": q.as_of,
    }


def _calculate(_ctx: ToolContext, p: _CalcParams) -> dict[str, Any]:
    try:
        return {"expression": p.expression, "result": evaluate(p.expression)}
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


def _plan(_ctx: ToolContext, p: _PlanParams) -> dict[str, Any]:
    plan = savings_plan(p.goal, p.months, p.annual_rate_pct, p.start_amount)
    return {
        "currency": CURRENCY,
        "monthly_amount": plan.monthly,
        "months": plan.months,
        "goal": plan.goal,
        "start_amount": plan.start_amount,
        "total_contributions": plan.total_contributions,
        "interest_earned": plan.interest,
    }


class _LawParams(BaseModel):
    query: str = Field(
        min_length=1, max_length=500, description="Pytanie lub słowa kluczowe, po polsku"
    )
    as_of: dt.date | None = Field(
        None, description="Data, na którą szukać przepisów (RRRR-MM-DD); domyślnie dziś"
    )


def _law(ctx: ToolContext, p: _LawParams) -> dict[str, Any]:
    day = p.as_of or ctx.today
    try:
        with ctx.session_factory() as db:
            found = knowledge.search(db, knowledge.get_embedder(), p.query, day)
    except httpx.HTTPError as exc:
        raise ToolError("Baza przepisów jest chwilowo niedostępna") from exc
    # The stored result is cut at MAX_RESULT_CHARS, which would break the cited-source list:
    # shorten the passage texts until all of them fit.
    numbers = [next(ctx.passage_numbers) for _ in found]
    for cap in (1200, 900, 600, 400):
        passages = [
            {
                "n": n,
                "act": f.act_title,
                "act_key": f.act_key,
                "dz_u_ref": f.dz_u_ref,
                "unit": f.unit,
                "text": f.text if len(f.text) <= cap else f.text[:cap].rstrip() + "…",
                "version_date": f.version_date,
                "in_force_from": f.in_force_from,
                "in_force_to": f.in_force_to,
                "source_url": f.source_url,
            }
            for n, f in zip(numbers, found, strict=True)
        ]
        result = {"as_of": day, "passages": passages}
        if len(json.dumps(result, default=str, ensure_ascii=False)) <= MAX_RESULT_CHARS:
            break
    return result


def builtin_tools() -> dict[str, Tool]:
    tools = [
        Tool(
            "get_month_summary",
            "Sprawdzam podsumowanie miesiąca",
            "Przychody, wydatki, nadwyżka i wydatki według kategorii w jednym miesiącu. "
            "Kategoria z in_budget=false to pieniądze odłożone na oszczędności lub "
            "inwestycje, nie wydatek.",
            _MonthParams,
            _month_summary,
        ),
        Tool(
            "spending_by_category",
            "Liczę wydatki według kategorii",
            "Wydatki według kategorii w zakresie miesięcy, ze zmianą względem poprzedniego "
            "miesiąca. Do trendów bierz co najmniej 3 miesiące. Miesiąc spoza "
            "months_with_transactions nie ma danych, a nie zerowe wydatki. Kategoria z "
            "in_budget=false to pieniądze odłożone na oszczędności lub inwestycje, nie wydatek.",
            _RangeParams,
            _spending,
        ),
        Tool(
            "search_transactions",
            "Szukam transakcji",
            "Wyszukuje transakcje użytkownika po opisie, kategorii i datach (maks. 50).",
            _SearchParams,
            _search,
        ),
        Tool(
            "get_portfolio",
            "Przeglądam portfel",
            "Pozycje portfela z wartością, zyskiem i różnicą względem docelowej alokacji.",
            _NoParams,
            _portfolio,
        ),
        Tool(
            "portfolio_insights",
            "Analizuję portfel",
            "Analiza portfela z zapisanych danych: efekt kursowy (część zysku z ceny i z kursu "
            "waluty), ekspozycja walutowa i rynkowa z rynkiem dominującym oraz największe "
            "spółki po rozbiciu funduszy. Ekspozycja z estimate=true to szacunek.",
            _NoParams,
            _insights,
        ),
        Tool(
            "get_profile",
            "Sprawdzam profil inwestycyjny",
            "Profil inwestycyjny użytkownika i docelowa alokacja aktywów.",
            _NoParams,
            _profile,
        ),
        Tool(
            "get_quote",
            "Sprawdzam notowanie",
            "Ostatnie zapisane notowanie symbolu (bez pobierania z internetu).",
            _QuoteParams,
            _quote,
        ),
        Tool(
            "calculate",
            "Liczę",
            "Dokładny kalkulator. Używaj go do każdej arytmetyki.",
            _CalcParams,
            _calculate,
        ),
        Tool(
            "savings_plan",
            "Planuję oszczędzanie",
            "Miesięczna kwota potrzebna do osiągnięcia celu w danym czasie, "
            "opcjonalnie z oprocentowaniem i kwotą startową.",
            _PlanParams,
            _plan,
        ),
    ]
    return {t.name: t for t in tools}


def _cut(result: dict[str, Any]) -> dict[str, Any]:
    """The JSON-safe result, cut when over the size limit."""
    text = json.dumps(result, ensure_ascii=False)
    if len(text) <= MAX_RESULT_CHARS:
        return result
    return {"truncated": True, "partial_json": text[:MAX_RESULT_CHARS]}


def call(
    registry: dict[str, Tool], ctx: ToolContext, name: str, args: dict[str, Any]
) -> ToolOutcome:
    """Runs a tool; every failure becomes an error result for the model."""
    started = time.monotonic()
    tool = registry.get(name)
    full: dict[str, Any] | None = None
    png: bytes | None = None
    try:
        if tool is None:
            raise ToolError(f"Nieznane narzędzie: {name}")
        try:
            params = tool.params.model_validate(args)
        except ValidationError as exc:
            reasons = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise ToolError(f"Nieprawidłowe argumenty: {reasons}") from exc
        raw = tool.run(ctx, params)
        png = raw.pop(PNG_KEY, None)
        safe = json.loads(json.dumps(raw, default=str, ensure_ascii=False))
        status, result, full = "ok", _cut(safe), safe  # Decimal and dates became strings
        if tool.source == "sandbox" and safe.get("error"):
            status = "error"  # a failed program is shown as failed but keeps its text
    except ToolError as exc:
        status, result = "error", {"error": str(exc)}
    except Exception as exc:
        status, result = "error", {"error": f"Narzędzie nie zadziałało ({type(exc).__name__})"}
    ms = int((time.monotonic() - started) * 1000)
    return ToolOutcome(status, result, ms, full, png)


class _CodeParams(BaseModel):
    code: str = Field(min_length=1, max_length=4000, description="Program w Pythonie")


def sandbox_data(ctx: ToolContext) -> dict[str, Any]:
    """The current user's data for one run: no ids, e-mail or name, and no network calls."""
    today = ctx.today
    start = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    for _ in range(SANDBOX_TX_MONTHS - 2):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    with ctx.session_factory() as db:
        txs = transactions.export_rows(db, ctx.user_id, start, today + dt.timedelta(days=1))
        months = budget.month_summaries(
            db, ctx.user_id, today.strftime("%Y-%m"), SANDBOX_SUMMARY_MONTHS
        )
        held = portfolio.summary(db, ctx.user_id, cached_only=True)
    return {
        "transactions": [
            [t.date, t.amount, t.category_name, t.in_budget, t.description] for t in txs
        ],
        "monthly": [
            [m.month, m.income, m.expenses, m.balance, m.surplus] for m in reversed(months)
        ],
        "holdings": [
            [p.name, p.symbol, p.asset_class, p.quantity, p.value or 0, p.cost or 0]
            for p in held.summary.positions
        ],
        "fx": [[c, r] for c, r in sorted(held.rates.items())],
    }


def _run_python(ctx: ToolContext, p: _CodeParams) -> dict[str, Any]:
    data = json.loads(json.dumps(sandbox_data(ctx), default=str))
    r = sandbox.run_program(p.code, data)  # looked up on the module: tests replace it
    result: dict[str, Any] = {"text": r.text, "error": r.error, "chart": r.png is not None}
    if r.png is not None and not r.error:
        result[PNG_KEY] = r.png
    return result


REGISTRY = builtin_tools()

# Only the analyst gets these (`Specialist.sandbox_tools`) and only while Docker and the image
# are there (`sandbox.status`); never part of REGISTRY.
SANDBOX_TOOLS = {
    "run_python": Tool(
        "run_python",
        "Wykres z kodu",
        "Rysuje wykres programem w Pythonie (pandas), uruchamianym w izolowanej piaskownicy bez "
        "internetu. Zwraca wykres i tekst z print(). Zawsze zaczynaj od `from stocky import "
        "data, chart`. Dane (ostatnie 36 miesięcy) to funkcje zwracające DataFrame: "
        "data.transactions() [kolumny: date (datetime), amount (ujemna = wydatek), category, "
        "in_budget, description, month ('2026-10')], data.monthly() [month, income, expenses, "
        "balance, surplus], data.holdings() [name, symbol, asset_class, quantity, value, cost], "
        "data.fx() [currency, rate]. Wykresy: chart.line(df, x, y), chart.bar(df, x, y), "
        "chart.stacked(df, x, [y1, y2]), chart.scatter(df, x, y), chart.pie(df, labels, values); "
        "y może być listą kolumn; opcjonalnie title=. Nie ma innych nazw kolumn ani zmiennych: "
        "agreguj sam przez groupby/resample, a 'dziś' to df.date.max(). Wydatki: "
        "df[df.amount < 0], suma przez .abs(). Przykład 1 (tygodniowo): "
        "from stocky import data, chart\n"
        "df = data.transactions()\n"
        "df = df[(df.category == 'Jedzenie') & (df.amount < 0)]\n"
        "w = df.set_index('date').resample('W')['amount'].sum().abs().reset_index()\n"
        "chart.line(w, 'date', 'amount', title='Jedzenie tygodniowo'). "
        "Przykład 2 (kategorie): from stocky import data, chart\n"
        "df = data.transactions()\n"
        "df = df[df.month == df.month.max()]\n"
        "df = df[df.amount < 0].groupby('category')['amount'].sum().abs().reset_index()\n"
        "chart.pie(df, 'category', 'amount', title='Wydatki wg kategorii'). "
        "Kod do 4000 znaków.",
        _CodeParams,
        _run_python,
        source="sandbox",
    )
}

# Only the legal specialist gets these (`Specialist.knowledge_tools`); never part of REGISTRY.
KNOWLEDGE_TOOLS = {
    "search_law": Tool(
        "search_law",
        "Szukanie w ustawach",
        "Szuka w tekstach ustaw (PIT, IKE/IKZE, OKI, PPK) przepisów obowiązujących w danym "
        "dniu. Zwraca ponumerowane fragmenty z artykułem, wersją i datami obowiązywania.",
        _LawParams,
        _law,
        source="knowledge",
    )
}
