"""MCP server "stockatoo-market": public market data over stdio.

Run: `python -m coffer.market.mcp_server` (or `make mcp-market`). It takes only public
identifiers (symbols, search text, currency pairs), opens no database session and never sees
user data, so any MCP client (the advisor, Claude Desktop, the Inspector) can use it.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from coffer.analytics.market import price_stats as compute_stats
from coffer.market import service as market

mcp = FastMCP("stockatoo-market")

UNKNOWN = "Nie znaleziono symbolu"
UNAVAILABLE = "Źródło danych rynkowych jest niedostępne"

Symbol = Annotated[str, Field(description="Symbol Yahoo Finance, np. PKN.WA, AAPL, ^GSPC")]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _page(symbol: str, suffix: str = "") -> str:
    return market.QUOTE_PAGE.format(symbol) + suffix


def _guard(symbol: str) -> str:
    sym = market.normalize_symbol(symbol)
    if sym is None:
        raise ToolError(UNKNOWN)
    return sym


def _fetch[T](read: Callable[[], T]) -> T:
    """Runs a market.service call; a source failure becomes a readable tool error."""
    try:
        return read()
    except Exception as exc:
        raise ToolError(f"{UNAVAILABLE} ({type(exc).__name__})") from exc


@mcp.tool()
def get_quote(symbol: Symbol) -> dict[str, Any]:
    """Aktualne notowanie instrumentu: cena, waluta, zmiana dzienna w procentach."""
    sym = _guard(symbol)
    try:
        quotes = market.get_quotes([sym])
    except market.MarketDataUnavailable as exc:
        raise ToolError(UNAVAILABLE) from exc
    if sym not in quotes:
        raise ToolError(UNKNOWN)
    q = quotes[sym]
    return {
        "symbol": q.symbol,
        "price": str(q.price),
        "currency": q.currency,
        "change_pct": None if q.change_pct is None else str(q.change_pct),
        "fetched_at": q.as_of.isoformat(timespec="seconds"),
        "source_url": _page(sym),
    }


@mcp.tool()
def price_stats(
    symbol: Symbol,
    period: Annotated[Literal["1mo", "3mo", "6mo", "1y", "5y"], Field(description="Okres")] = "1y",
) -> dict[str, Any]:
    """Zmiana ceny, minimum i maksimum zamknięcia w wybranym okresie."""
    sym = _guard(symbol)
    history = _fetch(lambda: market.price_history(sym, period))
    stats = compute_stats(history.points) if history else None
    if history is None or stats is None:
        raise ToolError(UNKNOWN)

    def s(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    return {
        "symbol": sym,
        "period": period,
        "currency": history.currency,
        "first": s(stats.first),
        "last": s(stats.last),
        "change": s(stats.change),
        "change_pct": s(stats.change_pct),
        "min": s(stats.minimum),
        "min_date": stats.min_date.isoformat(),
        "max": s(stats.maximum),
        "max_date": stats.max_date.isoformat(),
        "fetched_at": history.fetched_at.isoformat(timespec="seconds"),
        "source_url": history.source_url,
    }


@mcp.tool()
def company_profile(symbol: Symbol) -> dict[str, Any]:
    """Profil spółki: nazwa, sektor, branża, kraj, strona www, krótki opis."""
    sym = _guard(symbol)
    profile = _fetch(lambda: market.company_profile(sym))
    if profile is None:
        raise ToolError(UNKNOWN)
    return {
        "symbol": profile.symbol,
        "name": profile.name,
        "sector": profile.sector,
        "industry": profile.industry,
        "country": profile.country,
        "website": profile.website,
        "description": profile.summary,
        "fetched_at": profile.fetched_at.isoformat(timespec="seconds"),
        "source_url": profile.source_url,
    }


@mcp.tool()
def ticker_news(
    symbol: Symbol, limit: Annotated[int, Field(ge=1, le=8, description="Maks. liczba")] = 5
) -> dict[str, Any]:
    """Najnowsze wiadomości o spółce: tytuł, wydawca, data, link."""
    sym = _guard(symbol)
    items = _fetch(lambda: market.ticker_news(sym, limit))
    return {
        "symbol": sym,
        "news": [
            {
                "title": i.title,
                "publisher": i.publisher,
                "published_at": i.published_at.isoformat(timespec="seconds")
                if i.published_at
                else None,
                "url": i.url,
            }
            for i in items
        ],
        "fetched_at": _now(),
        "source_url": _page(sym, "/news"),
    }


@mcp.tool()
def search_symbol(
    query: Annotated[str, Field(max_length=50, description="Nazwa spółki, np. Orlen")],
) -> dict[str, Any]:
    """Wyszukuje symbole giełdowe po nazwie (do 5 wyników), np. Orlen -> PKN.WA."""
    matches = _fetch(lambda: market.search_symbols(query, 5))
    return {
        "query": query,
        "matches": [
            {"symbol": m.symbol, "name": m.name, "exchange": m.exchange, "type": m.type}
            for m in matches
        ],
        "fetched_at": _now(),
        "source_url": "https://finance.yahoo.com/lookup",
    }


@mcp.tool()
def fx_rate(
    pair: Annotated[str, Field(description="Para walut, np. USDPLN albo USD/PLN")],
) -> dict[str, Any]:
    """Kurs wymiany walut (np. USDPLN)."""
    code = pair.replace("/", "").replace("=X", "").strip().upper()
    if len(code) != 6 or not code.isalpha():
        raise ToolError("Podaj parę walut, np. USDPLN")
    rate = market.get_fx_quote(code[:3], code[3:])
    if rate is None:
        raise ToolError("Nie znaleziono kursu tej pary walut")
    return {
        "pair": code,
        "rate": str(rate[0]),
        "fetched_at": rate[1].isoformat(timespec="seconds"),
        "source_url": _page(f"{code}=X"),
    }


if __name__ == "__main__":
    mcp.run("stdio")
