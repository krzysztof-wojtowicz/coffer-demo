"""Portfolio exposure: currency effect, currency/market exposure and fund look-through.

Pure functions, no database, no HTTP. Money is rounded with `quantize` (2 places, half-up),
percentages half-up to 0.1. The caller passes already-valued inputs (PLN values, FX rates),
so nothing here changes how the existing portfolio totals are computed.
"""

import datetime as dt
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from coffer.core.money import ZERO, quantize

TENTH = Decimal("0.1")
HUNDRED = Decimal("100")
ONE = Decimal("1")
BASE_CURRENCY = "PLN"
GLOBAL = "globalne"
POLAND = "Polska"
OTHER = "Pozostałe"


def _pct(part: Decimal, total: Decimal) -> Decimal:
    return (part * HUNDRED / total).quantize(TENTH, rounding=ROUND_HALF_UP)


# ---- currency effect (D1) ----


@dataclass(frozen=True)
class FxLot:
    """One foreign-currency lot. `cost`/`value` are in the holding currency."""

    holding_id: int
    symbol: str | None
    name: str
    currency: str
    cost: Decimal
    value: Decimal
    value_pln: Decimal | None  # at today's rate for "bez daty zakupu"; None = not convertible
    purchase_date: dt.date | None
    rate_then: Decimal | None  # PLN per unit on the purchase date
    rate_now: Decimal | None
    priced: bool = True  # False: `value` is only the cost, so the price part is unknown


@dataclass(frozen=True)
class FxPosition:
    key: str
    symbol: str | None
    name: str
    currency: str
    price_part: Decimal | None  # None = a lot has no quote
    currency_part: Decimal
    total_gain: Decimal | None


@dataclass(frozen=True)
class CurrencyEffect:
    positions: list[FxPosition]
    price_part: Decimal | None
    currency_part: Decimal | None  # None (all three) when no lot can be split
    total_gain: Decimal | None
    undated_value: Decimal  # "bez daty zakupu" (PLN)
    undated_holding_ids: list[int]
    no_rate_holding_ids: list[int]  # "brak kursu z dnia zakupu"


@dataclass(frozen=True)
class FxSplit:
    price_part: Decimal
    currency_part: Decimal


def fx_split(
    quantity: Decimal,
    purchase_price: Decimal,
    current_price: Decimal,
    purchase_rate: Decimal,
    current_rate: Decimal,
) -> FxSplit:
    """Gain of a lot in PLN: price part at today's rate, currency part on the cost."""
    return FxSplit(
        quantize(quantity * (current_price - purchase_price) * current_rate),
        quantize(quantity * purchase_price * (current_rate - purchase_rate)),
    )


def currency_effect(lots: Sequence[FxLot]) -> CurrencyEffect:
    """Split the PLN gain of foreign lots into price part and currency part.

    price = (value - cost) x rate_now; currency = cost x (rate_now - rate_then). Together they
    equal value x rate_now - cost x rate_then, the gain at historical cost. PLN lots are ignored.
    """
    groups: dict[str, list[FxLot]] = {}
    undated_value = ZERO
    undated: list[int] = []
    no_rate: list[int] = []
    for lot in lots:
        if lot.currency == BASE_CURRENCY:
            continue
        if lot.purchase_date is None:
            undated_value += lot.value_pln or ZERO
            undated.append(lot.holding_id)
        elif lot.rate_then is None or lot.rate_now is None:
            no_rate.append(lot.holding_id)
        else:
            sym = (lot.symbol or "").strip().upper()
            groups.setdefault(sym or f"id:{lot.holding_id}", []).append(lot)
    positions = []
    for key, group in groups.items():
        # Per lot the quantity is folded into cost and value (quantity 1).
        splits = [
            fx_split(ONE, x.cost, x.value, x.rate_then or ZERO, x.rate_now or ZERO) for x in group
        ]
        ccy = sum((x.currency_part for x in splits), ZERO)
        price = sum((x.price_part for x in splits), ZERO) if all(x.priced for x in group) else None
        positions.append(
            FxPosition(
                key,
                group[0].symbol,
                group[0].name,
                group[0].currency,
                price,
                ccy,
                None if price is None else price + ccy,
            )
        )
    positions.sort(key=lambda p: (-abs(p.currency_part), p.key))
    prices = [p.price_part for p in positions]
    price_total = None if None in prices else sum(prices, ZERO)  # type: ignore[arg-type]
    ccy_total = sum((p.currency_part for p in positions), ZERO)
    if not positions:  # PLN-only, or nothing to split: unknown, not zero
        price_total = ccy_total = None
    return CurrencyEffect(
        positions=positions,
        price_part=price_total,
        currency_part=ccy_total,
        total_gain=None if price_total is None or ccy_total is None else price_total + ccy_total,
        undated_value=quantize(undated_value),
        undated_holding_ids=undated,
        no_rate_holding_ids=no_rate,
    )


# ---- currency exposure ----


@dataclass(frozen=True)
class Share:
    name: str
    value: Decimal
    share_pct: Decimal
    estimated: bool = False


def _shares(
    totals: Mapping[str, Decimal], estimated: Mapping[str, bool] | None = None
) -> list[Share]:
    total = sum(totals.values(), ZERO)
    if total <= 0:
        return []
    est = estimated or {}
    rows = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    return [Share(k, quantize(v), _pct(v, total), est.get(k, False)) for k, v in rows if v > 0]


def group_values[K](items: Iterable[tuple[K, str, Decimal]]) -> dict[K, tuple[str, Decimal]]:
    """Sum values by key; the first name seen is kept."""
    out: dict[K, tuple[str, Decimal]] = {}
    for key, name, value in items:
        out[key] = (
            out[key][0] if key in out else name,
            (out[key][1] if key in out else ZERO) + value,
        )
    return out


def currency_exposure(value_by_currency: Mapping[str, Decimal]) -> list[Share]:
    """PLN value per pricing currency -> share of the portfolio value, largest first."""
    return _shares(value_by_currency)


# ---- market exposure (D4) ----

INDEX_EXPOSURE_AS_OF = dt.date(2026, 12, 1)

# Approximate country weights per index, rounded from the issuers' factsheets. Each sums to 100.
INDEX_EXPOSURE: dict[str, dict[str, Decimal]] = {
    "msci_world": {
        "United States": Decimal("72"),
        "Japan": Decimal("5.5"),
        "Canada": Decimal("3.2"),
        "United Kingdom": Decimal("3.5"),
        "France": Decimal("2.8"),
        "Switzerland": Decimal("2.5"),
        "Germany": Decimal("2.3"),
        "Australia": Decimal("1.8"),
        OTHER: Decimal("6.4"),
    },
    "msci_acwi": {
        "United States": Decimal("64"),
        "Japan": Decimal("5"),
        "United Kingdom": Decimal("3"),
        "China": Decimal("3"),
        "Canada": Decimal("3"),
        "France": Decimal("2.5"),
        "Switzerland": Decimal("2.2"),
        "Germany": Decimal("2"),
        "India": Decimal("2"),
        OTHER: Decimal("13.3"),
    },
    "msci_em": {
        "China": Decimal("28"),
        "India": Decimal("18"),
        "Taiwan": Decimal("18"),
        "South Korea": Decimal("10"),
        "Brazil": Decimal("5"),
        OTHER: Decimal("21"),
    },
    "stoxx600": {
        "United Kingdom": Decimal("22"),
        "France": Decimal("17"),
        "Switzerland": Decimal("14"),
        "Germany": Decimal("14"),
        "Netherlands": Decimal("7"),
        "Sweden": Decimal("6"),
        "Denmark": Decimal("5"),
        "Italy": Decimal("4"),
        "Spain": Decimal("4"),
        OTHER: Decimal("7"),
    },
    "sp500": {"United States": Decimal("100")},
    "nasdaq100": {"United States": Decimal("100")},
    "wig20": {POLAND: Decimal("100")},
    "mwig40": {POLAND: Decimal("100")},
}

# Known fund tickers -> index key. FTSE All-World funds are approximated by MSCI ACWI.
FUND_INDEX: dict[str, str] = {
    "VWCE.DE": "msci_acwi",
    "VWRL.L": "msci_acwi",
    "VWRA.L": "msci_acwi",
    "IWDA.AS": "msci_world",
    "EUNL.DE": "msci_world",
    "SWDA.L": "msci_world",
    "SPY": "sp500",
    "VOO": "sp500",
    "IVV": "sp500",
    "CSPX.L": "sp500",
    "SXR8.DE": "sp500",
    "QQQ": "nasdaq100",
    "EQQQ.L": "nasdaq100",
    "EIMI.L": "msci_em",
    "VFEM.L": "msci_em",
    "EXSA.DE": "stoxx600",
    "ETFBW20TR.WA": "wig20",
    "ETFBM40TR.WA": "mwig40",
}

_SUFFIX_COUNTRY = {
    "WA": POLAND,
    "DE": "Germany",
    "L": "United Kingdom",
    "AS": "Netherlands",
    "PA": "France",
    "MI": "Italy",
    "SW": "Switzerland",
    "TO": "Canada",
}
_CURRENCY_COUNTRY = {
    "PLN": POLAND,
    "USD": "United States",
    "EUR": "Eurozone",
    "GBP": "United Kingdom",
    "CHF": "Switzerland",
}


def listing_country(symbol: str | None) -> str | None:
    """Country of the exchange a ticker is listed on; a bare ticker is a US listing."""
    sym = (symbol or "").strip().upper()
    if not sym or "=" in sym or "-" in sym:
        return None
    if "." not in sym:
        return "United States"
    return _SUFFIX_COUNTRY.get(sym.rsplit(".", 1)[1])


def normalize_country(country: str | None) -> str | None:
    c = (country or "").strip()
    return POLAND if c.lower() in ("poland", "polska") else (c or None)


@dataclass(frozen=True)
class MarketItem:
    symbol: str | None
    asset_class: str
    currency: str
    value: Decimal  # PLN
    country: str | None = None  # company country from the profile, stocks only


@dataclass(frozen=True)
class MarketExposure:
    countries: list[Share]
    dominant: str | None
    as_of: dt.date = INDEX_EXPOSURE_AS_OF


def _item_split(item: MarketItem) -> tuple[Mapping[str, Decimal], bool]:
    """Country weights (sum 100) of one holding, and whether they are an estimate."""
    sym = (item.symbol or "").strip().upper()
    listing = listing_country(sym)
    if item.asset_class in ("commodity", "crypto"):
        return {GLOBAL: HUNDRED}, False
    if item.asset_class == "etf":
        index = FUND_INDEX.get(sym)
        if index:
            return INDEX_EXPOSURE[index], True
        return {listing or _CURRENCY_COUNTRY.get(item.currency, GLOBAL): HUNDRED}, True
    if item.asset_class == "stock":
        if item.country:
            return {item.country: HUNDRED}, False
        if listing:
            # A Polish listing is the home market of the app: treat it as the company country.
            return {listing: HUNDRED}, listing != POLAND
    return {_CURRENCY_COUNTRY.get(item.currency, GLOBAL): HUNDRED}, item.asset_class != "cash"


def market_exposure(items: Sequence[MarketItem]) -> MarketExposure:
    totals: dict[str, Decimal] = {}
    estimated: dict[str, bool] = {}
    for item in items:
        if item.value <= 0:
            continue
        weights, est = _item_split(item)
        for country, w in weights.items():
            totals[country] = totals.get(country, ZERO) + item.value * w / HUNDRED
            estimated[country] = estimated.get(country, False) or est
    countries = _shares(totals, estimated)
    named = [c for c in countries if c.name not in (GLOBAL, OTHER)]
    top = named or countries
    return MarketExposure(countries, top[0].name if top else None)


# ---- fund look-through (D5) ----


@dataclass(frozen=True)
class FundHolding:
    symbol: str | None
    name: str
    weight_pct: Decimal  # of the fund


@dataclass(frozen=True)
class LookFund:
    symbol: str
    name: str
    value: Decimal  # PLN
    holdings: list[FundHolding] | None  # None = no fund data
    sectors: Mapping[str, Decimal] = field(default_factory=dict)  # weight in the fund, %


@dataclass(frozen=True)
class LookStock:
    symbol: str | None
    name: str
    value: Decimal  # PLN


@dataclass(frozen=True)
class LookCompany:
    symbol: str | None
    name: str
    weight_pct: Decimal  # of the portfolio
    direct: bool
    fund_count: int
    funds: list[str]


@dataclass(frozen=True)
class Sector:
    name: str
    share_pct: Decimal  # of the portfolio, fund part only


@dataclass(frozen=True)
class LookThrough:
    companies: list[LookCompany]
    sectors: list[Sector]
    other_in_funds_pct: Decimal  # fund value not covered by the top holdings
    no_data: list[str]  # fund symbols without fund data
    no_data_pct: Decimal  # their share of the portfolio
    other_assets_pct: Decimal  # everything that is neither a direct stock nor a fund


def _key(symbol: str | None, name: str) -> str:
    sym = (symbol or "").strip().upper()
    return sym or "n:" + re.sub(r"[^a-z0-9]", "", name.lower())


def look_through(
    stocks: Sequence[LookStock], funds: Sequence[LookFund], total: Decimal
) -> LookThrough:
    """Weight direct stocks and the top holdings of each fund by their share of `total`.

    `total` is the whole portfolio value, so cash, bonds and funds without data have their own
    buckets and companies + other_in_funds + no_data + other_assets add up to 100.
    """
    if total <= 0:
        return LookThrough([], [], ZERO, [], ZERO, ZERO)
    weight: dict[str, Decimal] = {}
    meta: dict[str, tuple[str | None, str]] = {}
    via: dict[str, list[str]] = {}
    direct: set[str] = set()
    for s in stocks:
        k = _key(s.symbol, s.name)
        weight[k] = weight.get(k, ZERO) + s.value * HUNDRED / total
        meta.setdefault(k, (s.symbol, s.name))
        direct.add(k)
    # Fund holdings without a symbol match a direct stock by normalised name.
    by_name = {_key(None, s.name): _key(s.symbol, s.name) for s in stocks}
    sectors: dict[str, Decimal] = {}
    other = ZERO
    has_fund_data = False
    no_data: list[str] = []
    no_data_value = ZERO
    for f in funds:
        if f.holdings is None:
            no_data.append(f.symbol)
            no_data_value += f.value
            continue
        share = f.value / total  # fraction of the portfolio
        listed = sum((h.weight_pct for h in f.holdings), ZERO)
        scale = HUNDRED / listed if listed > HUNDRED else ONE  # never more than the whole fund
        for h in f.holdings:
            k = _key(h.symbol, h.name)
            k = by_name.get(k, k)
            weight[k] = weight.get(k, ZERO) + share * h.weight_pct * scale
            meta.setdefault(k, (h.symbol, h.name))
            via.setdefault(k, []).append(f.symbol)
        other += share * max(HUNDRED - listed, ZERO)
        has_fund_data = True
        for sector, w in f.sectors.items():
            sectors[sector] = sectors.get(sector, ZERO) + share * w
    companies = [
        LookCompany(
            symbol=meta[k][0],
            name=meta[k][1],
            weight_pct=w.quantize(TENTH, rounding=ROUND_HALF_UP),
            direct=k in direct,
            fund_count=len(via.get(k, [])),
            funds=via.get(k, []),
        )
        for k, w in weight.items()
    ]
    companies.sort(key=lambda c: (-c.weight_pct, c.name))
    no_data_pct = _pct(no_data_value, total)
    other_assets_pct = _pct(
        max(
            total - sum((s.value for s in stocks), ZERO) - sum((f.value for f in funds), ZERO), ZERO
        ),
        total,
    )
    other_pct = other.quantize(TENTH, rounding=ROUND_HALF_UP)
    if has_fund_data:  # rounding drift of the other buckets lands here, so the total is 100
        rest = (
            HUNDRED - sum((c.weight_pct for c in companies), ZERO) - no_data_pct - other_assets_pct
        )
        other_pct = max(rest, ZERO)
    return LookThrough(
        companies=companies,
        sectors=sorted(
            (Sector(s, w.quantize(TENTH, rounding=ROUND_HALF_UP)) for s, w in sectors.items()),
            key=lambda x: (-x.share_pct, x.name),
        ),
        other_in_funds_pct=other_pct,
        no_data=no_data,
        no_data_pct=no_data_pct,
        other_assets_pct=other_assets_pct,
    )
