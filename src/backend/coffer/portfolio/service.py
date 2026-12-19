import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from coffer.analytics.allocation import AllocationGap, allocation_gap
from coffer.analytics.exposure import (
    CurrencyEffect,
    FxLot,
    LookFund,
    LookStock,
    LookThrough,
    MarketExposure,
    MarketItem,
    Share,
    currency_effect,
    currency_exposure,
    group_values,
    look_through,
    market_exposure,
    normalize_country,
)
from coffer.analytics.exposure import FundHolding as LookHolding
from coffer.analytics.portfolio import (
    BASE_CURRENCY,
    HoldingInput,
    PortfolioSummary,
    portfolio_summary,
)
from coffer.core.db import get_owned
from coffer.market import service as market
from coffer.portfolio.models import Holding
from coffer.portfolio.schemas import HoldingCreate, HoldingUpdate
from coffer.profile import service as profile_service

log = logging.getLogger(__name__)


def list_for_user(db: Session, user_id: int) -> list[Holding]:
    stmt = select(Holding).where(Holding.user_id == user_id).order_by(Holding.id)
    return list(db.scalars(stmt))


def get(db: Session, user_id: int, holding_id: int) -> Holding | None:
    return get_owned(db, Holding, user_id, holding_id)


def create(db: Session, user_id: int, data: HoldingCreate) -> Holding:
    holding = Holding(user_id=user_id, **data.model_dump())
    db.add(holding)
    db.commit()
    db.refresh(holding)
    return holding


def update(db: Session, user_id: int, holding_id: int, data: HoldingUpdate) -> Holding | None:
    holding = get(db, user_id, holding_id)
    if holding is None:
        return None
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(holding, field, value)
    db.commit()
    db.refresh(holding)
    return holding


def delete(db: Session, user_id: int, holding_id: int) -> bool:
    holding = get(db, user_id, holding_id)
    if holding is None:
        return False
    db.delete(holding)
    db.commit()
    return True


def quote_ticker(symbol: str, asset_class: str) -> str:
    """Yahoo ticker for a holding. A bare crypto symbol ("BTC") is a different instrument on
    Yahoo (a stock/ETF), so it is mapped to its USD pair ("BTC-USD"); the USD quote is then
    converted to PLN like any other foreign-currency price. Explicit pairs are kept as typed.
    """
    sym = symbol.strip().upper()
    if asset_class == "crypto" and "-" not in sym and "=" not in sym and sym.isalnum():
        return f"{sym}-USD"
    return sym


@dataclass(frozen=True)
class Price:
    price: Decimal
    currency: str
    as_of: datetime | None = None


def quoted_symbols(db: Session) -> list[str]:
    """Every Yahoo ticker held by any user (global, no user data), for the price job."""
    rows = db.execute(
        select(Holding.symbol, Holding.asset_class).where(Holding.symbol.is_not(None))
    )
    return sorted({quote_ticker(sym, asset_class) for sym, asset_class in rows if sym})


def holding_currencies(db: Session) -> list[str]:
    """Distinct holding currencies across users (global, no user data)."""
    return sorted(set(db.scalars(select(Holding.currency).distinct())))


def fetch_prices(symbols: list[str], db: Session | None = None) -> dict[str, Price] | None:
    """Market prices (with quote currency) by symbol; None when market data is unavailable.

    MarketDataUnavailable or any other provider failure degrades to None.
    """
    if not symbols:
        return {}
    try:
        quotes = market.get_quotes(symbols, db=db)
    except Exception:  # MarketDataUnavailable or a provider bug: degrade to no prices
        log.warning("market data unavailable", exc_info=True)
        return None
    return {
        sym: Price(
            Decimal(str(q.price)),
            str(q.currency or BASE_CURRENCY).upper(),
            getattr(q, "as_of", None),
        )
        for sym, q in quotes.items()
        if q is not None
    }


def fetch_fx_rates(
    currencies: set[str],
    db: Session | None = None,
    as_of: dict[str, datetime] | None = None,
) -> dict[str, Decimal]:
    """currency -> PLN rate; currencies without a rate are simply left out.

    When `as_of` is given it is filled with the timestamp of each rate.
    """
    rates: dict[str, Decimal] = {}
    for ccy in sorted(currencies - {BASE_CURRENCY}):
        try:
            found = market.get_fx_quote(ccy, BASE_CURRENCY, db)
        except Exception:  # contract says it never raises; stay defensive
            log.warning("fx rate unavailable for %s", ccy, exc_info=True)
            continue
        if found is not None and Decimal(str(found[0])) > 0:
            rates[ccy] = Decimal(str(found[0]))
            if as_of is not None:
                as_of[ccy] = found[1]
    return rates


def cached_prices(symbols: list[str], db: Session) -> dict[str, Price]:
    """Like `fetch_prices` but only today's stored quotes: no network, no writes."""
    stored = market.stored_quotes(db, symbols)
    return {
        sym: Price(Decimal(str(q.price)), str(q.currency or BASE_CURRENCY).upper(), q.as_of)
        for sym, q in stored.items()
    }


def cached_fx_rates(
    currencies: set[str], db: Session, as_of: dict[str, datetime]
) -> dict[str, Decimal]:
    """Like `fetch_fx_rates` but only stored rates (no network, no writes)."""
    rates: dict[str, Decimal] = {}
    pairs = {f"{c}{BASE_CURRENCY}=X": c for c in currencies - {BASE_CURRENCY}}
    for pair, q in market.stored_quotes(db, list(pairs)).items():
        if q.price > 0:
            rates[pairs[pair]] = Decimal(str(q.price))
            as_of[pairs[pair]] = q.as_of
    return rates


@dataclass(frozen=True)
class SummaryResult:
    summary: PortfolioSummary
    currencies: dict[int, str]
    prices_available: bool
    quote_times: dict[int, datetime]
    prices_as_of: datetime | None
    target: AllocationGap | None
    rates: dict[str, Decimal]


def summary(db: Session, user_id: int, cached_only: bool = False) -> SummaryResult:
    """`cached_only`: use stored quotes and FX rates only (no network, nothing written)."""
    holdings = list_for_user(db, user_id)
    tickers = {h.id: quote_ticker(h.symbol, h.asset_class) for h in holdings if h.symbol}
    symbols = sorted(set(tickers.values()))
    prices = cached_prices(symbols, db) if cached_only else fetch_prices(symbols, db)
    known = prices or {}
    quoted = {hid: known.get(t) for hid, t in tickers.items()}
    currencies = {h.currency for h in holdings} | {p.currency for p in known.values()}
    fx_times: dict[str, datetime] = {}
    rates = (
        cached_fx_rates(currencies, db, fx_times)
        if cached_only
        else fetch_fx_rates(currencies, db, fx_times)
    )
    inputs = []
    for h in holdings:
        q = quoted.get(h.id)
        inputs.append(
            HoldingInput(
                id=h.id,
                name=h.name,
                symbol=h.symbol,
                asset_class=h.asset_class,
                quantity=h.quantity,
                purchase_price=h.purchase_price,
                manual_value=h.manual_value,
                market_price=q.price if q else None,
                currency=h.currency,
                price_currency=q.currency if q else None,
                purchase_date=h.purchase_date,
                created_at=h.created_at,
            )
        )
    if not cached_only:
        db.commit()  # persist quotes/FX stored by the market module (global table, no user data)
    quote_times = {hid: q.as_of for hid, q in quoted.items() if q is not None and q.as_of}
    used_times = list(quote_times.values()) + list(fx_times.values())
    result = portfolio_summary(inputs, rates)
    profile = profile_service.get(db, user_id)
    target = allocation_gap(result.allocation, profile_service.target(profile)) if profile else None
    return SummaryResult(
        summary=result,
        currencies={h.id: h.currency for h in holdings},
        prices_available=prices is not None,
        quote_times=quote_times,
        prices_as_of=min(used_times) if used_times else None,
        target=target,
        rates=rates,
    )


@dataclass(frozen=True)
class InsightsResult:
    empty: bool
    total_value: Decimal
    currency_effect: CurrencyEffect
    currency_exposure: list[Share]
    market_exposure: MarketExposure
    look_through: LookThrough
    prices_as_of: datetime | None
    fund_data_as_of: datetime | None
    fx_missing: list[str]
    source: str = "Yahoo Finance"


def insights(db: Session, user_id: int, cached_only: bool = False) -> InsightsResult:
    """Currency effect, currency/market exposure and fund look-through of the user's portfolio.

    `cached_only`: stored quotes, FX rates, fund data and company countries only (no network,
    nothing written). The page and the advisor read the same caches, so they agree.
    """
    result = summary(db, user_id, cached_only)
    holdings = {h.id: h for h in list_for_user(db, user_id)}
    valued = {v.id: v for v in result.summary.holdings if v.converted}
    rates = result.rates
    lot_list = [
        (pos, lot)
        for pos in result.summary.positions
        for lot in pos.lots
        if lot.currency != BASE_CURRENCY
    ]
    then = market.fx_on_many(
        [(lot.currency, lot.purchase_date) for _, lot in lot_list if lot.purchase_date],
        db,
        not cached_only,
    )
    lots = [
        FxLot(
            holding_id=lot.holding_id,
            symbol=pos.symbol,
            name=pos.name,
            currency=lot.currency,
            cost=lot.cost,
            value=lot.value,
            value_pln=valued[lot.holding_id].current_value if lot.holding_id in valued else None,
            purchase_date=lot.purchase_date,
            rate_then=then.get((lot.currency, lot.purchase_date)) if lot.purchase_date else None,
            rate_now=rates.get(lot.currency),
            priced=lot.value_source != "cost",
        )
        for pos, lot in lot_list
    ]

    tickers = {
        hid: quote_ticker(sym, holdings[hid].asset_class)
        for hid in valued
        if (sym := holdings[hid].symbol)
    }
    stock_tickers = [t for hid, t in tickers.items() if holdings[hid].asset_class == "stock"]
    fund_tickers = [t for hid, t in tickers.items() if holdings[hid].asset_class == "etf"]
    countries = market.company_countries(stock_tickers, db, not cached_only)
    fund_info = market.fund_data_many(fund_tickers, db, not cached_only)
    if not cached_only:
        db.commit()  # persist FX rates, fund data and countries (global tables, no user data)

    items = [
        MarketItem(
            tickers.get(hid),
            holdings[hid].asset_class,
            holdings[hid].currency,
            v.current_value,
            normalize_country(countries.get(tickers.get(hid, ""))),
        )
        for hid, v in valued.items()
    ]
    stocks = group_values(
        (tickers[hid], holdings[hid].name, v.current_value)
        for hid, v in valued.items()
        if hid in tickers and holdings[hid].asset_class == "stock"
    )
    fund_values = group_values(
        (tickers[hid], holdings[hid].name, v.current_value)
        for hid, v in valued.items()
        if hid in tickers and holdings[hid].asset_class == "etf"
    )
    funds = []
    for ticker, (name, value) in fund_values.items():
        data = fund_info.get(ticker)
        funds.append(
            LookFund(
                ticker,
                name,
                value,
                [LookHolding(x.symbol, x.name, x.weight_pct) for x in data.holdings]
                if data
                else None,
                data.sectors if data else {},
            )
        )
    fetched = [d.fetched_at for d in fund_info.values() if d is not None]
    look = look_through(
        [LookStock(t, n, v) for t, (n, v) in stocks.items()], funds, result.summary.total_value
    )
    by_currency = group_values(
        (holdings[i].currency, "", v.current_value) for i, v in valued.items()
    )
    return InsightsResult(
        empty=not holdings,
        total_value=result.summary.total_value,
        currency_effect=currency_effect(lots),
        currency_exposure=currency_exposure({k: v for k, (_, v) in by_currency.items()}),
        market_exposure=market_exposure(items),
        look_through=look,
        prices_as_of=result.prices_as_of,
        fund_data_as_of=min(fetched) if fetched else None,
        fx_missing=result.summary.fx_missing,
    )
