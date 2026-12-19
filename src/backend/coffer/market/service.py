"""Quotes and FX rates from Yahoo Finance via `yfinance`; no API keys. Two cache layers:
1. in memory (process-local, ~5 minutes);
2. optionally the `market_quotes` table (one persisted quote per symbol and day), used only
   when the caller passes a `db` session.
`get_quotes` raises `MarketDataUnavailable` when nothing could be served.
"""

import logging
import math
import re
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

import httpx

from coffer.core.money import quantize

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

CACHE_TTL_S = 300.0


class MarketDataUnavailable(Exception):
    """The market data source could not be reached."""


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: Decimal
    currency: str
    change_pct: Decimal | None
    as_of: datetime


_lock = threading.Lock()
_quote_cache: dict[str, tuple[float, Quote | None]] = {}
_fx_cache: dict[tuple[str, str], tuple[float, Decimal | None, datetime]] = {}
HTTP_TIMEOUT_S = 10.0

FX_PLACES = Decimal("0.000001")


class _UnknownSymbol(Exception):
    pass


def clear_cache() -> None:
    with _lock:
        _quote_cache.clear()
        _fx_cache.clear()
        _probe_ok_at.clear()


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    try:
        return Decimal(str(f))
    except InvalidOperation:
        return None


def _is_unknown_symbol_error(exc: Exception) -> bool:
    """yfinance raises lookup-style errors for unknown tickers; anything else is the network.

    Note: without network yfinance may also end in a KeyError, so callers confirm an
    "unknown" verdict with `_source_reachable()` before trusting (and caching) it.
    """
    if isinstance(exc, OSError):  # requests / curl_cffi / socket errors
        return False
    if isinstance(exc, KeyError | ValueError | TypeError | IndexError | AttributeError):
        return True
    try:
        from yfinance.exceptions import YFException, YFRateLimitError
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, YFException) and not isinstance(exc, YFRateLimitError)


PROBE_URL = "https://query1.finance.yahoo.com/"
PROBE_TTL_S = 30.0
_probe_ok_at: list[float] = []


def _source_reachable() -> bool:
    """Cheap connectivity check of Yahoo Finance (any HTTP response counts as reachable)."""
    now = time.monotonic()
    with _lock:
        if _probe_ok_at and now - _probe_ok_at[0] < PROBE_TTL_S:
            return True
    try:
        httpx.get(PROBE_URL, timeout=3.0)
    except httpx.HTTPError:
        return False
    with _lock:
        _probe_ok_at[:] = [now]
    return True


def _fetch_quote(symbol: str) -> Quote:
    """Fetch one quote. Raises _UnknownSymbol for missing tickers, other errors for network."""
    import yfinance as yf

    try:

        def read() -> tuple[Any, Any, Any]:
            info = yf.Ticker(symbol).fast_info
            return info["lastPrice"], info["previousClose"], info["currency"]

        raw_last, raw_prev, currency = _with_timeout(read)
        last = _to_decimal(raw_last)
        prev = _to_decimal(raw_prev)
    except Exception as exc:
        if _is_unknown_symbol_error(exc):
            raise _UnknownSymbol(symbol) from exc
        raise
    if last is None or not currency:
        raise _UnknownSymbol(symbol)
    change = quantize((last - prev) * 100 / prev) if prev else None
    return Quote(
        symbol=symbol,
        price=quantize(last),
        currency=str(currency).upper(),
        change_pct=change,
        as_of=datetime.now(UTC),
    )


# Yahoo tickers (AAPL, PKO.WA, BTC-USD, ^GSPC, USDPLN=X). yfinance puts the symbol into the
# request URL path, so anything else (/, ?, #, spaces, long input) is rejected.
_SYMBOL_RE = re.compile(r"[A-Z0-9^][A-Z0-9.=^-]{0,19}")


def normalize_symbol(symbol: str) -> str | None:
    """Upper-cased Yahoo ticker, or None when it is not a plausible ticker."""
    sym = symbol.strip().upper()
    return sym if _SYMBOL_RE.fullmatch(sym) else None


def _normalize_symbols(symbols: list[str]) -> list[str]:
    out: list[str] = []
    for s in symbols:
        sym = normalize_symbol(s)
        if sym and sym not in out:
            out.append(sym)
    return out


def _today() -> date:
    return datetime.now(UTC).date()


DB_QUOTE_MAX_AGE = timedelta(hours=6)


def _db_quotes(
    db: "Session", symbols: list[str], max_age: timedelta | None = DB_QUOTE_MAX_AGE
) -> dict[str, Quote]:
    """Today's persisted quotes, optionally only those fetched within `max_age`.

    Errors degrade to an empty result.
    """
    from sqlalchemy import select

    from coffer.market.models import MarketQuote

    if not symbols:
        return {}
    stmt = select(MarketQuote).where(
        MarketQuote.symbol.in_(symbols), MarketQuote.quote_date == _today()
    )
    if max_age is not None:
        stmt = stmt.where(MarketQuote.fetched_at >= datetime.now(UTC) - max_age)
    try:
        with db.begin_nested():  # SAVEPOINT: a failure must not poison the caller's transaction
            rows = db.scalars(stmt).all()
    except Exception:
        log.warning("market_quotes read failed", exc_info=True)
        return {}
    return {
        r.symbol: Quote(
            symbol=r.symbol,
            price=r.price,
            currency=r.currency,
            change_pct=r.change_pct,
            as_of=r.fetched_at,
        )
        for r in rows
    }


def _upsert_quotes(db: "Session", quotes: Sequence[Quote]) -> None:
    """UPSERT one row per (symbol, day) inside a SAVEPOINT; the caller commits.

    Errors are logged and swallowed (the caller's transaction stays usable).
    """
    from sqlalchemy.dialects.postgresql import insert

    from coffer.market.models import MarketQuote

    if not quotes:
        return
    try:
        with db.begin_nested():
            for q in quotes:
                values = {
                    "symbol": q.symbol,
                    "quote_date": q.as_of.astimezone(UTC).date(),
                    "price": q.price,
                    "currency": q.currency[:3],
                    "change_pct": q.change_pct,
                    "source": "yahoo",
                    "fetched_at": q.as_of,
                }
                stmt = insert(MarketQuote).values(**values)
                db.execute(
                    stmt.on_conflict_do_update(
                        constraint="pk_market_quotes",
                        set_={k: v for k, v in values.items() if k not in ("symbol", "quote_date")},
                    )
                )
    except Exception:
        log.warning("market_quotes write failed", exc_info=True)


def get_quotes(symbols: list[str], db: "Session | None" = None) -> dict[str, Quote]:
    """Current quotes keyed by (upper-cased) symbol: memory, then today's `market_quotes`
    row (only with `db`), then the source (persisted when `db` is given).

    Unknown symbols are skipped. Raises MarketDataUnavailable when the source cannot be
    reached and no quote could be returned.
    """
    now = time.monotonic()
    result: dict[str, Quote] = {}
    pending: list[str] = []
    for sym in _normalize_symbols(symbols):
        with _lock:
            cached = _quote_cache.get(sym)
        if cached is not None and now - cached[0] < CACHE_TTL_S:
            if cached[1] is not None:
                result[sym] = cached[1]
            continue
        pending.append(sym)
    if db is not None:
        stored = _db_quotes(db, pending)
        with _lock:
            for sym, q in stored.items():
                _quote_cache[sym] = (now, q)
        result.update(stored)
        pending = [s for s in pending if s not in stored]
    network_error: Exception | None = None
    fresh: list[Quote] = []
    for sym in pending:
        if network_error is not None:  # source is down: serve only from cache
            continue
        try:
            quote: Quote | None = _fetch_quote(sym)
        except _UnknownSymbol:
            if not _source_reachable():  # offline yfinance looks like "unknown symbol"
                network_error = MarketDataUnavailable("Źródło danych rynkowych nieosiągalne")
                continue
            quote = None
        except Exception as exc:
            network_error = exc
            continue
        with _lock:
            _quote_cache[sym] = (now, quote)
        if quote is not None:
            result[sym] = quote
            fresh.append(quote)
    if db is not None:
        _upsert_quotes(db, fresh)
    if network_error is not None and not result:
        raise MarketDataUnavailable(str(network_error)) from network_error
    return result


def stored_quotes(
    db: "Session", symbols: list[str], max_age: timedelta | None = None
) -> dict[str, Quote]:
    """Today's persisted quotes for `symbols`, newer than `max_age` when given (no network)."""
    return _db_quotes(db, _normalize_symbols(symbols), max_age)


@dataclass(frozen=True)
class FetchResult:
    quotes: list[Quote]
    failed: list[str]


def fetch_quotes(symbols: list[str]) -> FetchResult:
    """Force-fetch quotes from the source (network only: no database). Never raises."""
    now = time.monotonic()
    fresh: list[Quote] = []
    failed: list[str] = []
    for sym in _normalize_symbols(symbols):
        try:
            quote = _fetch_quote(sym)
        except Exception:
            failed.append(sym)
            continue
        with _lock:
            _quote_cache[sym] = (now, quote)
        fresh.append(quote)
    return FetchResult(fresh, failed)


def store_quotes(db: "Session", quotes: Sequence[Quote]) -> None:
    """UPSERT quotes for their day (SAVEPOINT; the caller commits)."""
    _upsert_quotes(db, quotes)


def _fetch_fx_rate(pair: str) -> Decimal | None:
    """Last price of a Yahoo FX pair (e.g. USDPLN=X). Errors propagate."""
    import yfinance as yf

    return _to_decimal(_with_timeout(lambda: yf.Ticker(pair).fast_info["lastPrice"]))


def get_fx_quote(
    from_ccy: str, to_ccy: str, db: "Session | None" = None
) -> tuple[Decimal, datetime] | None:
    """Exchange rate from_ccy -> to_ccy (6 decimal places, half-up) with its timestamp.

    Same currency gives (1, now) without network. Unknown pair or any error gives None;
    never raises. Order: memory, today's `market_quotes` row (with `db`), source.
    """
    src, dst = from_ccy.strip().upper(), to_ccy.strip().upper()
    if not src.isalpha() or not dst.isalpha():  # also keeps the pair a safe ticker
        return None
    if src == dst:
        return Decimal("1"), datetime.now(UTC)
    key = (src, dst)
    pair = f"{src}{dst}=X"
    now = time.monotonic()
    with _lock:
        cached = _fx_cache.get(key)
    if cached is not None and now - cached[0] < CACHE_TTL_S:
        return None if cached[1] is None else (cached[1], cached[2])
    if db is not None:
        stored = _db_quotes(db, [pair]).get(pair)
        if stored is not None:
            stored_rate = stored.price.quantize(FX_PLACES, rounding=ROUND_HALF_UP)
            with _lock:
                _fx_cache[key] = (now, stored_rate, stored.as_of)
            return stored_rate, stored.as_of
    try:
        raw = _fetch_fx_rate(pair)
    except Exception as exc:
        if not _is_unknown_symbol_error(exc) or not _source_reachable():
            return None  # network problem: do not cache
        raw = None
    if raw is None and not _source_reachable():
        return None
    rate = raw.quantize(FX_PLACES, rounding=ROUND_HALF_UP) if raw is not None and raw > 0 else None
    fetched = datetime.now(UTC)
    with _lock:
        _fx_cache[key] = (now, rate, fetched)
    if rate is None:
        return None
    if db is not None:
        _upsert_quotes(db, [Quote(pair, rate, dst, None, fetched)])
    return rate, fetched


def _with_timeout[T](func: Callable[[], T], timeout: float = HTTP_TIMEOUT_S) -> T:
    """Run a blocking yfinance call in a worker thread; TimeoutError after `timeout` seconds.

    The worker is abandoned (daemon thread) when it overruns, so callers are never blocked.
    """
    box: list[Any] = []
    error: list[BaseException] = []

    def run() -> None:
        try:
            box.append(func())
        except BaseException as exc:  # re-raised in the caller's thread
            error.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError("Źródło danych rynkowych nie odpowiedziało na czas")
    if error:
        raise error[0]
    return box[0]


# ---- public market data for the MCP server: history, profile, news, symbol search ----
# Each result carries `fetched_at` and `source_url`. Errors other than "nothing found" propagate
# so the MCP server can tell "unknown symbol" from "source down".

HISTORY_PERIODS = ("1mo", "3mo", "6mo", "1y", "5y")
PROFILE_SUMMARY_MAX = 600
NEWS_TITLE_MAX = 200
QUOTE_PAGE = "https://finance.yahoo.com/quote/{}"


@dataclass(frozen=True)
class PriceHistory:
    symbol: str
    currency: str | None
    points: list[tuple[date, Decimal]]  # daily closes, oldest first
    fetched_at: datetime
    source_url: str


@dataclass(frozen=True)
class CompanyProfile:
    symbol: str
    name: str
    sector: str | None
    industry: str | None
    country: str | None
    website: str | None
    summary: str | None
    fetched_at: datetime
    source_url: str


@dataclass(frozen=True)
class NewsItem:
    title: str
    publisher: str | None
    published_at: datetime | None
    url: str
    fetched_at: datetime
    source_url: str


@dataclass(frozen=True)
class SymbolMatch:
    symbol: str
    name: str | None
    exchange: str | None
    type: str | None


def _text(value: Any, max_len: int | None = None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()[:max_len]


def price_history(symbol: str, period: str) -> PriceHistory | None:
    """Daily closes for `period`; None for an unknown symbol or an empty series."""
    import yfinance as yf

    sym = normalize_symbol(symbol)
    if sym is None or period not in HISTORY_PERIODS:
        return None
    frame = _with_timeout(lambda: yf.Ticker(sym).history(period=period, interval="1d"))
    points: list[tuple[date, Decimal]] = []
    for index, value in frame["Close"].items():
        price = _to_decimal(value)
        if price is not None and price > 0:
            points.append((index.date(), quantize(price)))  # type: ignore[attr-defined]
    if not points:
        return None
    currency = _with_timeout(lambda: yf.Ticker(sym).fast_info["currency"])
    return PriceHistory(
        sym,
        str(currency).upper() if currency else None,
        points,
        datetime.now(UTC),
        QUOTE_PAGE.format(sym) + "/history",
    )


def company_profile(symbol: str) -> CompanyProfile | None:
    """Name, sector, industry, country, website and a short description; None when unknown."""
    import yfinance as yf

    sym = normalize_symbol(symbol)
    if sym is None:
        return None
    info = _with_timeout(lambda: dict(yf.Ticker(sym).info or {}))
    name = _text(info.get("longName")) or _text(info.get("shortName"))
    if name is None:
        return None
    return CompanyProfile(
        sym,
        name,
        _text(info.get("sector")),
        _text(info.get("industry")),
        _text(info.get("country")),
        _text(info.get("website")),
        _text(info.get("longBusinessSummary"), PROFILE_SUMMARY_MAX),
        datetime.now(UTC),
        QUOTE_PAGE.format(sym) + "/profile",
    )


def _published(value: Any) -> datetime | None:
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value, UTC)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None


def _news_item(raw: dict[str, Any], symbol: str, fetched: datetime) -> NewsItem | None:
    """One yfinance news entry (current `content` envelope or the legacy flat shape); None when
    it is about other companies only, has no title or has no http(s) link."""
    content = raw["content"] if isinstance(raw.get("content"), dict) else raw
    finance = content.get("finance")
    stock_tickers = finance.get("stockTickers") if isinstance(finance, dict) else None
    related = {t.get("symbol") for t in stock_tickers or [] if isinstance(t, dict)}
    related |= set(content.get("relatedTickers") or [])
    title = _text(content.get("title"), NEWS_TITLE_MAX)
    url = None
    for key in ("canonicalUrl", "clickThroughUrl"):
        link = content.get(key)
        if isinstance(link, dict) and link.get("url"):
            url = link["url"]
            break
    url = url or content.get("link")
    if symbol not in related or title is None:
        return None
    if not (isinstance(url, str) and url.startswith(("https://", "http://"))):
        return None
    provider = content.get("provider")
    publisher = (
        provider.get("displayName") if isinstance(provider, dict) else None
    ) or content.get("publisher")
    return NewsItem(
        title,
        _text(publisher),
        _published(content.get("pubDate") or content.get("providerPublishTime")),
        url,
        fetched,
        QUOTE_PAGE.format(symbol) + "/news",
    )


def ticker_news(symbol: str, limit: int = 5) -> list[NewsItem]:
    """Newest news about the ticker; items whose related tickers lack it are dropped, because
    Yahoo mixes in headlines about unrelated companies."""
    import yfinance as yf

    sym = normalize_symbol(symbol)
    if sym is None:
        return []
    limit = max(1, min(limit, 8))
    raw_items = _with_timeout(lambda: list(yf.Ticker(sym).get_news(count=limit * 3) or []))
    fetched = datetime.now(UTC)
    items = [
        item
        for raw in raw_items
        if isinstance(raw, dict) and (item := _news_item(raw, sym, fetched)) is not None
    ]
    items.sort(key=lambda i: i.published_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return items[:limit]


def search_symbols(query: str, limit: int = 5) -> list[SymbolMatch]:
    """Yahoo symbol search, e.g. "Orlen" -> PKN.WA."""
    import yfinance as yf

    query = query.strip()[:50]
    if not query:
        return []
    limit = max(1, min(limit, 5))
    raw = _with_timeout(lambda: list(yf.Search(query, max_results=limit).quotes or []))
    matches: list[SymbolMatch] = []
    for item in raw:
        sym = normalize_symbol(str(item.get("symbol") or "")) if isinstance(item, dict) else None
        if sym is not None:
            matches.append(
                SymbolMatch(
                    sym,
                    _text(item.get("longname")) or _text(item.get("shortname")),
                    _text(item.get("exchDisp")) or _text(item.get("exchange")),
                    _text(item.get("typeDisp")) or _text(item.get("quoteType")),
                )
            )
    return matches[:limit]


# ---- portfolio insights: historical FX, fund composition, company country ----
# Global caches (no user data). Network fetches of one call run in parallel, each with its own
# `_with_timeout`; database reads and writes stay on the caller's thread and session.

FX_LOOKBACK_DAYS = 5
FUND_MAX_AGE = timedelta(days=7)
PROFILE_MAX_AGE = timedelta(days=7)
WEIGHT_PLACES = Decimal("0.0001")
MAX_WORKERS = 8


def _gather[K, V](func: Callable[[K], V], keys: Sequence[K]) -> dict[K, V | Exception]:
    """Run `func` for every key in worker threads; an error becomes the value."""
    if not keys:
        return {}

    def safe(key: K) -> V | Exception:
        try:
            return func(key)
        except Exception as exc:
            return exc

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(keys))) as pool:
        return dict(zip(keys, pool.map(safe, keys), strict=True))


def _fetch_fx_history(pair: str, start: date, end: date) -> list[tuple[date, Decimal]]:
    """Daily closes of a Yahoo FX pair in [start, end]. Errors propagate."""
    import yfinance as yf

    frame = _with_timeout(
        lambda: yf.Ticker(pair).history(
            start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(), interval="1d"
        )
    )
    points = []
    for index, value in frame["Close"].items():
        rate = _to_decimal(value)
        if rate is not None and rate > 0:
            points.append((index.date(), rate))  # type: ignore[attr-defined]
    return sorted(points)


def _fx_row(
    db: "Session", ccy: str, start: date, end: date, exact: bool = False
) -> tuple[date, Decimal] | None:
    """Stored rate asked for on `end` (`exact`), else the one from the latest trading day in
    [start, end]; errors degrade to None."""
    from sqlalchemy import select

    from coffer.market.models import FxDailyRate

    try:
        with db.begin_nested():
            row = db.scalars(
                select(FxDailyRate)
                .where(
                    FxDailyRate.currency == ccy,
                    FxDailyRate.rate_date == end
                    if exact
                    else FxDailyRate.trading_date.between(start, end),
                )
                .order_by(FxDailyRate.trading_date.desc())
                .limit(1)
            ).first()
    except Exception:
        log.warning("fx_daily_rates read failed", exc_info=True)
        return None
    return (row.rate_date, row.rate_to_pln) if row is not None else None


def _fx_store(db: "Session", ccy: str, day: date, trading_day: date, rate: Decimal) -> None:
    """Cache under the requested day, so a weekend request hits its own row next time."""
    from sqlalchemy.dialects.postgresql import insert

    from coffer.market.models import FxDailyRate

    values = {
        "currency": ccy,
        "rate_date": day,
        "trading_date": trading_day,
        "rate_to_pln": rate,
        "fetched_at": datetime.now(UTC),
    }
    try:
        with db.begin_nested():
            db.execute(insert(FxDailyRate).values(**values).on_conflict_do_nothing())
    except Exception:
        log.warning("fx_daily_rates write failed", exc_info=True)


def fx_on_many(
    pairs: Sequence[tuple[str, date]], db: "Session | None" = None, fetch: bool = True
) -> dict[tuple[str, date], Decimal | None]:
    """PLN per 1 unit of each currency on each day, or on the last earlier trading day within
    5 days; None when unknown or unreachable (never raises, never a later day).

    An exact stored day wins. Without `fetch` the nearest earlier stored day is used. With
    `fetch` anything but an exact hit goes to the source (in parallel) and the rate is stored
    under the requested day, with its trading day, once the day is older than 5 days (a
    recent rate may still be revised). Past rates never change, so rows never expire. The
    caller commits.
    """
    out: dict[tuple[str, date], Decimal | None] = {}
    todo: dict[tuple[str, date], tuple[str, date]] = {}  # normalised key -> caller's key
    for ccy_raw, on in dict.fromkeys(pairs):
        ccy = ccy_raw.strip().upper()
        key = (ccy_raw, on)
        if not ccy.isalpha() or len(ccy) != 3:
            out[key] = None
            continue
        if ccy == "PLN":
            out[key] = Decimal("1")
            continue
        earliest = on - timedelta(days=FX_LOOKBACK_DAYS)
        exact = _fx_row(db, ccy, on, on, exact=True) if db is not None else None
        if exact is not None:
            out[key] = exact[1]
        elif not fetch:
            near = _fx_row(db, ccy, earliest, on) if db is not None else None
            out[key] = near[1] if near else None
        else:
            todo[(ccy, on)] = key
    fetched = _gather(
        lambda k: _fetch_fx_history(f"{k[0]}PLN=X", k[1] - timedelta(days=FX_LOOKBACK_DAYS), k[1]),
        list(todo),
    )
    for (ccy, on), points in fetched.items():
        key = todo[(ccy, on)]
        found = [] if isinstance(points, Exception) else [p for p in points if p[0] <= on]
        if isinstance(points, Exception):
            log.warning("fx history unavailable for %s", ccy, exc_info=points)
        if not found:
            out[key] = None
            continue
        day, raw = found[-1]
        rate = raw.quantize(FX_PLACES, rounding=ROUND_HALF_UP)
        # A rate for today (intraday) or a recent weekend is not final yet: keep refetching.
        if db is not None and on < _today() - timedelta(days=FX_LOOKBACK_DAYS):
            _fx_store(db, ccy, on, day, rate)
        out[key] = rate
    return out


def fx_on(
    currency: str, on: date, db: "Session | None" = None, fetch: bool = True
) -> Decimal | None:
    """Single-pair `fx_on_many`."""
    return fx_on_many([(currency, on)], db, fetch)[(currency, on)]


@dataclass(frozen=True)
class FundHolding:
    symbol: str | None
    name: str
    weight_pct: Decimal  # of the fund


@dataclass(frozen=True)
class FundData:
    symbol: str
    holdings: list[FundHolding]  # top holdings only
    sectors: dict[str, Decimal]  # sector -> % of the fund
    fetched_at: datetime


def _fetch_fund_payload(symbol: str) -> dict[str, Any] | None:
    """Top holdings and sectors from the source; None when it has no fund data."""
    import yfinance as yf

    def read() -> tuple[Any, Any]:
        data = yf.Ticker(symbol).funds_data
        return data.top_holdings, data.sector_weightings

    try:
        top, sectors = _with_timeout(read)
    except Exception as exc:
        if "No Fund data" in str(exc):  # yfinance raises RuntimeError for non-funds
            return None
        if _is_unknown_symbol_error(exc) and _source_reachable():
            return None
        raise
    holdings = []
    for sym, row in top.iterrows() if top is not None else []:
        weight = _to_decimal(row.get("Holding Percent"))
        if weight is not None and weight > 0:
            holdings.append(
                {
                    "symbol": str(sym).strip().upper() or None,
                    "name": _text(row.get("Name"), 120) or str(sym),
                    "weight_pct": str((weight * 100).quantize(WEIGHT_PLACES)),
                }
            )
    sector_map = {
        str(k): str((w * 100).quantize(WEIGHT_PLACES))
        for k, v in (sectors or {}).items()
        if (w := _to_decimal(v)) is not None and w > 0
    }
    if not holdings and not sector_map:
        return None
    return {"holdings": holdings, "sectors": sector_map}


def _parse_fund(symbol: str, payload: dict[str, Any], fetched_at: datetime) -> FundData | None:
    if payload.get("no_data"):
        return None
    return FundData(
        symbol,
        [
            FundHolding(h["symbol"], h["name"], Decimal(h["weight_pct"]))
            for h in payload.get("holdings", [])
        ],
        {k: Decimal(v) for k, v in payload.get("sectors", {}).items()},
        fetched_at,
    )


def _cache_read[T](db: "Session", model: type[T], key: str) -> T | None:
    try:
        with db.begin_nested():
            return db.get(model, key)
    except Exception:
        log.warning("%s read failed", model.__tablename__, exc_info=True)  # type: ignore[attr-defined]
        return None


def _cache_write(db: "Session", model: Any, key: str, row: Any, **values: Any) -> None:
    try:
        with db.begin_nested():
            if row is None:
                db.add(model(symbol=key, **values))
            else:
                for k, v in values.items():
                    setattr(row, k, v)
    except Exception:
        log.warning("%s write failed", model.__tablename__, exc_info=True)


def fund_data_many(
    symbols: Sequence[str], db: "Session", fetch: bool = True
) -> dict[str, FundData | None]:
    """Top holdings and sector split per fund; None when the source has no data for it.

    Cached in `fund_data_cache` for 7 days, a fund without data too, so it is not retried on
    every page load. An unreachable source keeps serving the stale row. The caller commits.
    """
    from coffer.market.models import FundDataCache

    rows: dict[str, FundDataCache | None] = {}
    todo: list[str] = []
    for raw in symbols:
        sym = normalize_symbol(raw)
        if sym is None or sym in rows:
            continue
        rows[sym] = _cache_read(db, FundDataCache, sym)
        row = rows[sym]
        if fetch and (row is None or datetime.now(UTC) - row.fetched_at >= FUND_MAX_AGE):
            todo.append(sym)
    out: dict[str, FundData | None] = {
        sym: _parse_fund(sym, r.payload, r.fetched_at) if r else None for sym, r in rows.items()
    }
    for sym, payload in _gather(_fetch_fund_payload, todo).items():
        if isinstance(payload, Exception):
            log.warning("fund data unavailable for %s", sym, exc_info=payload)
            continue  # keep the stale row
        stored, now = payload or {"no_data": True}, datetime.now(UTC)
        _cache_write(db, FundDataCache, sym, rows[sym], payload=stored, fetched_at=now)
        out[sym] = _parse_fund(sym, stored, now)
    return out


def fund_data(symbol: str, db: "Session", fetch: bool = True) -> FundData | None:
    """Single-fund `fund_data_many`."""
    sym = normalize_symbol(symbol)
    return fund_data_many([symbol], db, fetch).get(sym) if sym else None


def _fetch_country(symbol: str) -> str | None:
    profile = company_profile(symbol)
    return profile.country if profile else None


def company_countries(
    symbols: Sequence[str], db: "Session", fetch: bool = True
) -> dict[str, str | None]:
    """Company country per symbol from `company_country_cache` (7 days, "unknown" cached too).

    Same pattern as `fund_data_many`: parallel fetch, stale row on source errors, caller commits.
    """
    from coffer.market.models import CompanyCountryCache

    rows: dict[str, CompanyCountryCache | None] = {}
    todo: list[str] = []
    for raw in symbols:
        sym = normalize_symbol(raw)
        if sym is None or sym in rows:
            continue
        rows[sym] = _cache_read(db, CompanyCountryCache, sym)
        row = rows[sym]
        if fetch and (row is None or datetime.now(UTC) - row.fetched_at >= PROFILE_MAX_AGE):
            todo.append(sym)
    out = {sym: r.country if r else None for sym, r in rows.items()}
    for sym, country in _gather(_fetch_country, todo).items():
        if isinstance(country, Exception):
            log.warning("company profile unavailable for %s", sym, exc_info=country)
            continue
        _cache_write(
            db, CompanyCountryCache, sym, rows[sym], country=country, fetched_at=datetime.now(UTC)
        )
        out[sym] = country
    return out
