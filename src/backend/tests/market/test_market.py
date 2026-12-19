from decimal import Decimal

import pytest
import requests
from sqlalchemy import func, select, text

from coffer.market import service
from coffer.market.models import MarketQuote


def _rate(from_ccy, to_ccy):
    quote = service.get_fx_quote(from_ccy, to_ccy)
    return None if quote is None else quote[0]


pytestmark = pytest.mark.usefixtures("fake_yf")

PRICE = {"lastPrice": 10.0, "previousClose": 10.0, "currency": "USD"}


def test_quotes_parsed_as_decimal(fake_yf):
    quotes = service.get_quotes(["aapl", " PKO.WA ", "AAPL", ""])
    assert list(quotes) == ["AAPL", "PKO.WA"]
    aapl = quotes["AAPL"]
    assert aapl.price == Decimal("190.13")  # ROUND_HALF_UP
    assert aapl.change_pct == Decimal("2.77")
    assert aapl.currency == "USD"
    assert aapl.as_of.tzinfo is not None
    assert quotes["PKO.WA"].currency == "PLN"


def test_zero_previous_close_gives_no_change(fake_yf):
    assert service.get_quotes(["MSFT"])["MSFT"].change_pct is None


def test_unknown_symbol_skipped(fake_yf):
    assert set(service.get_quotes(["AAPL", "NOPE"])) == {"AAPL"}
    assert service.get_quotes(["NOPE"]) == {}


def test_network_error_raises(fake_yf):
    fake_yf.fail = requests.exceptions.ConnectionError("down")
    with pytest.raises(service.MarketDataUnavailable):
        service.get_quotes(["AAPL"])


def test_cache(fake_yf):
    service.get_quotes(["AAPL", "NOPE"])
    service.get_quotes(["AAPL", "NOPE"])
    assert fake_yf.quote_calls == ["AAPL", "NOPE"]
    fake_yf.fail = requests.exceptions.ConnectionError("down")
    assert "AAPL" in service.get_quotes(["AAPL"])  # served from cache


def test_network_error_stops_fetching(fake_yf):
    fake_yf.prices.update({"A": PRICE, "B": PRICE, "C": PRICE})
    fake_yf.fail = requests.exceptions.ConnectionError("down")
    with pytest.raises(service.MarketDataUnavailable):
        service.get_quotes(["A", "B", "C"])
    assert fake_yf.quote_calls == ["A"]


def test_network_error_returns_cached(fake_yf):
    fake_yf.prices.update({"A": PRICE, "B": PRICE, "C": PRICE})
    service.get_quotes(["A"])
    fake_yf.fail_symbols["B"] = requests.exceptions.ConnectionError("down")
    assert set(service.get_quotes(["A", "B", "C"])) == {"A"}
    assert fake_yf.quote_calls == ["A", "B"]


def test_fx_rate_cached(fake_yf):
    fake_yf.prices["USDPLN=X"] = {"lastPrice": 3.987654, "currency": "PLN"}
    assert _rate("usd", "PLN") == Decimal("3.987654")
    fake_yf.fail = requests.exceptions.ConnectionError("down")
    assert _rate("USD", "PLN") == Decimal("3.987654")
    assert fake_yf.quote_calls == ["USDPLN=X"]


def test_fx_rate_rounding(fake_yf):
    fake_yf.prices["EURPLN=X"] = {"lastPrice": 4.2512345}
    assert _rate("EUR", "PLN") == Decimal("4.251235")


def test_fx_same_currency_no_network(fake_yf):
    assert _rate("PLN", "pln") == Decimal("1")
    assert fake_yf.quote_calls == []


def test_fx_unknown_pair_and_network_error(fake_yf):
    assert _rate("XXX", "PLN") is None
    fake_yf.fail = requests.exceptions.ConnectionError("down")
    assert _rate("USD", "PLN") is None


def test_offline_keyerror_is_network_error(fake_yf):
    # yfinance without network: connection fails internally, then surfaces as KeyError
    fake_yf.prices.clear()
    fake_yf.reachable = False
    with pytest.raises(service.MarketDataUnavailable):
        service.get_quotes(["A", "B", "C"])
    assert fake_yf.quote_calls == ["A"]
    assert service._quote_cache == {}
    fake_yf.reachable = True
    fake_yf.prices["A"] = PRICE
    assert "A" in service.get_quotes(["A"])  # nothing stale was cached


def test_offline_fx_not_cached(fake_yf):
    fake_yf.reachable = False
    assert _rate("USD", "PLN") is None
    assert service._fx_cache == {}
    fake_yf.reachable = True
    fake_yf.prices["USDPLN=X"] = {"lastPrice": 4.0}
    assert _rate("USD", "PLN") == Decimal("4.000000")


# Quote persistence


def _count(db):
    db.expire_all()
    return db.scalar(select(func.count()).select_from(MarketQuote))


def test_quote_is_persisted_and_read_back_from_db(db, fake_yf):
    first = service.get_quotes(["AAPL"], db)["AAPL"]
    assert _count(db) == 1
    assert fake_yf.quote_calls == ["AAPL"]
    service.clear_cache()
    second = service.get_quotes(["AAPL"], db)["AAPL"]
    assert fake_yf.quote_calls == ["AAPL"]  # not fetched again: taken from the database
    assert second.price == first.price == Decimal("190.13")
    assert second.currency == "USD"


def test_without_db_nothing_is_persisted(db, fake_yf):
    service.get_quotes(["AAPL"])
    assert _count(db) == 0


def test_fx_quote_persisted_with_timestamp(db, fake_yf):
    fake_yf.prices["USDPLN=X"] = {"lastPrice": 4.0123456, "previousClose": 4.0, "currency": "PLN"}
    found = service.get_fx_quote("USD", "PLN", db)
    assert found is not None and found[0] == Decimal("4.012346")
    service.clear_cache()
    calls = len(fake_yf.quote_calls)
    again = service.get_fx_quote("USD", "PLN", db)
    assert len(fake_yf.quote_calls) == calls
    assert again is not None and again[0] == Decimal("4.012346")


def test_get_quotes_leaves_commit_to_the_caller(db, fake_yf, test_engine):
    service.get_quotes(["AAPL"], db)
    db.rollback()
    assert _count(db) == 0
    service.clear_cache()
    service.get_quotes(["AAPL"], db)
    db.commit()
    assert _count(db) == 1


def test_stale_db_quote_is_not_served(db, fake_yf):
    service.get_quotes(["AAPL"], db)
    db.commit()
    db.execute(text("UPDATE market_quotes SET fetched_at = fetched_at - interval '7 hours'"))
    db.commit()
    service.clear_cache()
    fake_yf.prices["AAPL"] = {"lastPrice": 200.0, "previousClose": 190.0, "currency": "USD"}
    assert service.get_quotes(["AAPL"], db)["AAPL"].price == Decimal("200.00")


# Symbol validation
def test_malformed_symbols_never_reach_yfinance(fake_yf):
    evil = ["../../v1/finance/screener?x=1", "AAPL#frag", "A" * 500, "AA PL", "MSFT/../x"]
    quotes = service.get_quotes(["AAPL", *evil])
    assert fake_yf.quote_calls == ["AAPL"]
    assert list(quotes) == ["AAPL"]


def test_yahoo_style_symbols_still_work(fake_yf):
    fake_yf.prices["^GSPC"] = {"lastPrice": 1.0, "previousClose": 1.0, "currency": "USD"}
    service.get_quotes(["PKO.WA", "^GSPC", "BTC-USD", "USDPLN=X"])
    assert fake_yf.quote_calls == ["PKO.WA", "^GSPC", "BTC-USD", "USDPLN=X"]


# --- MCP market data server (add-advisor-mcp) ---

import asyncio  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402

import pandas as pd  # noqa: E402
import yfinance  # noqa: E402

NEWS_ENVELOPE = [
    {
        "id": "1",
        "content": {
            "title": "ORLEN publikuje wyniki",
            "provider": {"displayName": "Bankier"},
            "pubDate": "2026-12-01T10:00:00Z",
            "canonicalUrl": {"url": "https://news.example.test/orlen"},
            "finance": {"stockTickers": [{"symbol": "PKN.WA"}, {"symbol": "ORLEN.WA"}]},
        },
    },
    {
        "id": "2",
        "content": {
            "title": "Carlyle buys something unrelated",
            "provider": {"displayName": "Reuters"},
            "pubDate": "2026-12-02T10:00:00Z",
            "canonicalUrl": {"url": "https://news.example.test/carlyle"},
            "finance": {"stockTickers": [{"symbol": "CG"}]},
        },
    },
]


class _RichTicker:
    """Replaces yfinance.Ticker: quotes come from the shared FakeYF, the rest from here."""

    news_items: list = NEWS_ENVELOPE
    info_data: dict = {
        "longName": "Orlen S.A.",
        "sector": "Energy",
        "industry": "Oil & Gas Refining",
        "country": "Poland",
        "website": "https://www.orlen.pl",
        "longBusinessSummary": "x" * 2000,
    }

    def __init__(self, symbol, fake):
        self.symbol, self._fake = symbol, fake

    @property
    def fast_info(self):
        return self._fake.ticker(self.symbol).fast_info

    def get_news(self, count=10, tab="news"):
        return list(self.news_items)[:count]

    @property
    def news(self):
        return list(self.news_items)

    def history(self, period="1y", interval="1d", **kw):
        idx = pd.date_range("2026-11-01", periods=4, freq="D")
        return pd.DataFrame({"Close": [100.0, 90.5, 120.25, 110.0]}, index=idx)

    @property
    def info(self):
        return dict(self.info_data)

    def get_info(self):
        return dict(self.info_data)


class _FakeSearch:
    def __init__(self, query, *a, **kw):
        self.quotes = [
            {"symbol": "PKN.WA", "shortname": "ORLEN", "exchDisp": "Warsaw", "quoteType": "EQUITY"}
        ]
        self.news = []


@pytest.fixture
def rich_yf(fake_yf, monkeypatch):
    fake_yf.prices["PKN.WA"] = {"lastPrice": 80.5, "previousClose": 80.0, "currency": "PLN"}
    monkeypatch.setattr(yfinance, "Ticker", lambda s: _RichTicker(s, fake_yf))
    monkeypatch.setattr(yfinance, "Search", _FakeSearch)
    return fake_yf


def _items(result):
    if isinstance(result, dict):
        result = result.get("items") or result.get("news") or []
    return list(result)


def _field(item, *names):
    for n in names:
        if isinstance(item, dict) and n in item:
            return item[n]
        if hasattr(item, n):
            return getattr(item, n)
    raise AssertionError(f"none of {names} in {item!r}")


def test_news_keeps_only_items_related_to_the_symbol(rich_yf):
    items = _items(service.ticker_news("PKN.WA", 8))
    assert [_field(i, "title") for i in items] == ["ORLEN publikuje wyniki"]
    assert _field(items[0], "url", "link") == "https://news.example.test/orlen"


def test_news_without_related_items_is_empty(rich_yf):
    assert _items(service.ticker_news("AAPL", 8)) == []


def test_search_symbols_then_quote_at_service_level(rich_yf):
    matches = service.search_symbols("Orlen")
    assert _field(matches[0], "symbol") == "PKN.WA"
    quote = service.get_quotes([_field(matches[0], "symbol")])["PKN.WA"]
    assert quote.price == Decimal("80.50") and quote.currency == "PLN"


def _server():
    from coffer.market import mcp_server

    for value in vars(mcp_server).values():
        if type(value).__name__ == "FastMCP":
            return value
    raise AssertionError("coffer.market.mcp_server defines no FastMCP instance")


def _text(blocks) -> str:
    if isinstance(blocks, tuple):
        blocks = blocks[0]
    return "".join(getattr(b, "text", "") for b in blocks)


def _call(name, args) -> dict:
    """Tool result as a dict; a tool error (FastMCP ToolError, `isError` on the wire) as
    {"error": text}."""
    from mcp.server.fastmcp.exceptions import ToolError

    try:
        out = asyncio.run(_server().call_tool(name, args))
    except ToolError as exc:
        return {"error": str(exc)}
    return json.loads(_text(out))


def test_server_offers_the_six_market_tools(rich_yf):
    tools = asyncio.run(_server().list_tools())
    assert {t.name for t in tools} == {
        "get_quote",
        "price_stats",
        "company_profile",
        "ticker_news",
        "search_symbol",
        "fx_rate",
    }


def test_unknown_symbol_is_an_error_result_not_an_exception(rich_yf):
    result = _call("get_quote", {"symbol": "NOPE"})
    assert "Nie znaleziono symbolu" in json.dumps(result, ensure_ascii=False)


def test_quote_tool_has_decimal_strings_date_and_source(rich_yf):
    result = _call("get_quote", {"symbol": "PKN.WA"})
    assert str(result.get("price")) == "80.50"
    assert isinstance(result["price"], str)
    assert result["fetched_at"] and result["source_url"].startswith("https://")


def test_symbol_search_then_quote_through_the_tools(rich_yf):
    found = _call("search_symbol", {"query": "Orlen"})
    symbols = [m["symbol"] for m in found.get("matches") or found.get("results") or found["items"]]
    assert symbols[0] == "PKN.WA"
    assert _call("get_quote", {"symbol": symbols[0]})["price"] == "80.50"


def test_price_stats_tool_strings(rich_yf):
    result = _call("price_stats", {"symbol": "PKN.WA", "period": "1mo"})
    assert result["last"] == "110.00" or Decimal(result["last"]) == Decimal("110")
    assert Decimal(result["change_pct"]) == Decimal("10.00")
    assert Decimal(result["min"]) == Decimal("90.5") and Decimal(result["max"]) == Decimal("120.25")
    assert result["fetched_at"] and result["source_url"]


def test_price_stats_rejects_unknown_period(rich_yf):
    result = _call("price_stats", {"symbol": "PKN.WA", "period": "10y"})
    assert "error" in json.dumps(result).lower() or "błąd" in json.dumps(result).lower()


def test_profile_description_is_cut_to_600_chars(rich_yf):
    result = _call("company_profile", {"symbol": "PKN.WA"})
    assert result["name"] == "Orlen S.A." and result["sector"] == "Energy"
    assert len(result["description"]) <= 600


def test_news_tool_filters_and_has_publisher_date_url(rich_yf):
    result = _call("ticker_news", {"symbol": "PKN.WA", "limit": 8})
    items = result.get("items") or result.get("news") or []
    assert [i["title"] for i in items] == ["ORLEN publikuje wyniki"]
    assert items[0]["publisher"] == "Bankier" and items[0]["url"].startswith("https://")
    assert items[0].get("date") or items[0].get("published_at")


def test_malformed_symbol_is_refused_without_network(rich_yf):
    _call("get_quote", {"symbol": "../../etc"})
    assert rich_yf.quote_calls == []


def test_standalone_server_over_stdio_lists_and_calls_tools():
    """A real MCP client talks to `python -m coffer.market.mcp_server` (no network used)."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "coffer.market.mcp_server"])

    async def run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = {t.name for t in (await session.list_tools()).tools}
                res = await session.call_tool("get_quote", {"symbol": "AA PL"})  # invalid: local
                return names, res

    names, res = asyncio.run(asyncio.wait_for(run(), 60))
    assert {"get_quote", "ticker_news", "search_symbol", "fx_rate"} <= names
    assert (
        "error" in _text(res.content).lower()
        or res.isError
        or "Nie znaleziono" in _text(res.content)
    )


# --- add-portfolio-insights: historical FX and fund data (D2, D3) ---

import datetime as dt  # noqa: E402


def _fx_rate(res):
    """`fx_on` may return a bare Decimal, a (rate, ...) tuple or an object with `.rate`."""
    if res is None or isinstance(res, Decimal):
        return res
    if isinstance(res, tuple):
        return res[0]
    return getattr(res, "rate", getattr(res, "rate_to_pln", res))


SATURDAY = dt.date(2026, 12, 12)
FRIDAY = dt.date(2026, 12, 11)


def test_fx_on_exact_day(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {FRIDAY: "3.6000"}
    assert _fx_rate(service.fx_on("usd", FRIDAY, db=db)) == Decimal("3.6")


def test_fx_on_weekend_uses_last_earlier_trading_day(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {
        dt.date(2026, 12, 10): "3.55",
        FRIDAY: "3.60",
    }
    assert _fx_rate(service.fx_on("USD", SATURDAY, db=db)) == Decimal("3.6")


def test_fx_on_never_uses_a_later_day(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {dt.date(2026, 12, 14): "3.70"}
    assert service.fx_on("USD", SATURDAY, db=db) is None


def test_fx_on_gap_longer_than_five_days_is_unknown_not_zero(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {dt.date(2026, 12, 1): "3.50"}
    assert service.fx_on("USD", SATURDAY, db=db) is None


def test_fx_on_cache_hit_makes_no_fetch(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {FRIDAY: "3.60"}
    first = _fx_rate(service.fx_on("USD", FRIDAY, db=db))
    calls = len(fake_yf_data.history_calls)
    assert calls >= 1
    fake_yf_data.fail = requests.exceptions.ConnectionError("down")
    assert _fx_rate(service.fx_on("USD", FRIDAY, db=db)) == first
    assert len(fake_yf_data.history_calls) == calls


def test_fx_on_cached_rate_is_stored_in_the_global_table(fake_yf_data, db):
    fake_yf_data.fx_history["EUR"] = {FRIDAY: "4.30"}
    service.fx_on("EUR", FRIDAY, db=db)
    row = db.execute(text("SELECT rate_to_pln FROM fx_daily_rates WHERE currency = 'EUR'")).one()
    assert Decimal(row[0]) == Decimal("4.3")


FUND = {
    "top": [("AAPL", "Apple Inc", 0.07), ("MSFT", "Microsoft Corp", 0.06)],
    "sectors": {"technology": 0.3, "healthcare": 0.1},
}


def test_fund_data_is_cached_and_not_refetched(fake_yf_data, db):
    fake_yf_data.funds["SPY"] = FUND
    first = service.fund_data("SPY", db=db)
    assert first is not None and "Apple" in repr(first)
    assert fake_yf_data.funds_calls == ["SPY"]
    fake_yf_data.fail = requests.exceptions.ConnectionError("down")
    assert service.fund_data("SPY", db=db) is not None
    assert fake_yf_data.funds_calls == ["SPY"]


def test_fund_without_data_is_cached_as_no_data(fake_yf_data, db):
    assert service.fund_data("ETFBW20TR.WA", db=db) is None
    db.commit()  # the caller commits the cache row
    assert service.fund_data("ETFBW20TR.WA", db=db) is None
    assert fake_yf_data.funds_calls == ["ETFBW20TR.WA"]


def test_fund_data_older_than_seven_days_is_refreshed(fake_yf_data, db):
    fake_yf_data.funds["SPY"] = FUND
    service.fund_data("SPY", db=db)
    db.execute(text("UPDATE fund_data_cache SET fetched_at = now() - interval '8 days'"))
    db.commit()
    service.fund_data("SPY", db=db)
    assert fake_yf_data.funds_calls == ["SPY", "SPY"]


def test_fund_data_within_seven_days_is_not_refreshed(fake_yf_data, db):
    fake_yf_data.funds["SPY"] = FUND
    service.fund_data("SPY", db=db)
    db.execute(text("UPDATE fund_data_cache SET fetched_at = now() - interval '6 days'"))
    db.commit()
    service.fund_data("SPY", db=db)
    assert fake_yf_data.funds_calls == ["SPY"]


def test_fx_on_cached_earlier_day_is_not_used_for_a_later_exact_day(fake_yf_data, db):
    monday, wednesday = dt.date(2026, 12, 7), dt.date(2026, 12, 9)
    fake_yf_data.fx_history["USD"] = {monday: "3.50"}
    assert _fx_rate(service.fx_on("USD", monday, db=db)) == Decimal("3.5")
    db.commit()
    fake_yf_data.fx_history["USD"][wednesday] = "3.80"
    assert _fx_rate(service.fx_on("USD", wednesday, db=db, fetch=True)) == Decimal("3.8")


# --- add-portfolio-insights: company country cache and FX bookkeeping ---


def test_company_country_fetched_once_cached_and_refreshed_after_seven_days(fake_yf_data, db):
    fake_yf_data.info["AAPL"] = {"longName": "Apple Inc", "country": "United States"}
    assert service.company_countries(["AAPL"], db) == {"AAPL": "United States"}
    db.commit()
    assert service.company_countries(["AAPL"], db) == {"AAPL": "United States"}
    assert fake_yf_data.info_calls == ["AAPL"]
    db.execute(text("UPDATE company_country_cache SET fetched_at = now() - interval '8 days'"))
    db.commit()
    service.company_countries(["AAPL"], db)
    assert fake_yf_data.info_calls == ["AAPL", "AAPL"]


def test_company_country_unknown_is_cached_as_null(fake_yf_data, db):
    fake_yf_data.info["XYZ"] = {"longName": "Xyz"}
    assert service.company_countries(["XYZ"], db) == {"XYZ": None}
    db.commit()
    assert service.company_countries(["XYZ"], db) == {"XYZ": None}
    assert fake_yf_data.info_calls == ["XYZ"]
    assert db.execute(text("SELECT country FROM company_country_cache")).scalar() is None


def test_company_country_cache_only_makes_no_fetch(fake_yf_data, db):
    fake_yf_data.info["AAPL"] = {"longName": "Apple Inc", "country": "United States"}
    assert service.company_countries(["AAPL"], db, fetch=False) == {"AAPL": None}
    assert fake_yf_data.info_calls == []


def test_weekend_fx_is_stored_under_its_own_date_with_the_trading_date(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {FRIDAY: "3.60"}
    assert _fx_rate(service.fx_on("USD", SATURDAY, db=db)) == Decimal("3.6")
    db.commit()
    row = db.execute(
        text("SELECT rate_date, trading_date FROM fx_daily_rates WHERE currency = 'USD'")
    ).one()
    assert (row[0], row[1]) == (SATURDAY, FRIDAY)
    calls = len(fake_yf_data.history_calls)
    assert _fx_rate(service.fx_on("USD", SATURDAY, db=db)) == Decimal("3.6")
    assert len(fake_yf_data.history_calls) == calls


def test_fx_cache_only_lookback_uses_trading_date_and_never_a_later_day(fake_yf_data, db):
    fake_yf_data.fx_history["USD"] = {FRIDAY: "3.60"}
    service.fx_on("USD", SATURDAY, db=db)  # row: rate_date Saturday, trading_date Friday
    db.commit()
    sunday = dt.date(2026, 12, 13)
    assert _fx_rate(service.fx_on("USD", sunday, db=db, fetch=False)) == Decimal("3.6")
    assert service.fx_on("USD", dt.date(2026, 12, 10), db=db, fetch=False) is None
    # Saturday's row is within 5 days by rate_date, but Friday's rate is 6 days old
    assert service.fx_on("USD", dt.date(2026, 12, 17), db=db, fetch=False) is None
    assert fake_yf_data.history_calls.count("USDPLN=X") == 1


def test_fx_for_today_is_not_stored_as_todays_row_when_source_has_only_yesterday(fake_yf_data, db):
    today = dt.date.today()
    yesterday = today - dt.timedelta(days=1)
    fake_yf_data.fx_history["USD"] = {yesterday: "3.60"}
    service.fx_on("USD", today, db=db)  # value itself is unspecified (3.6 or None)
    db.commit()
    stored = db.execute(
        text("SELECT count(*) FROM fx_daily_rates WHERE rate_date = :d"), {"d": today}
    ).scalar()
    assert stored == 0
