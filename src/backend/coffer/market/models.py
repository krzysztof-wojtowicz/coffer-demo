import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, Date, DateTime, Numeric, PrimaryKeyConstraint, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from coffer.core.db import Base


class MarketQuote(Base):
    """One persisted quote per symbol and day. Global table: no user data."""

    __tablename__ = "market_quotes"
    __table_args__ = (
        PrimaryKeyConstraint("symbol", "quote_date", name="pk_market_quotes"),
        CheckConstraint("price > 0", name="ck_market_quotes_price"),
    )

    symbol: Mapped[str] = mapped_column(String(20))
    quote_date: Mapped[dt.date] = mapped_column(Date)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    currency: Mapped[str] = mapped_column(String(3))
    change_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    source: Mapped[str] = mapped_column(String(20), default="yahoo", server_default="yahoo")
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class FxDailyRate(Base):
    """Historical PLN rate of a currency on a day. Global table: past rates never change."""

    __tablename__ = "fx_daily_rates"
    __table_args__ = (PrimaryKeyConstraint("currency", "rate_date", name="pk_fx_daily_rates"),)

    currency: Mapped[str] = mapped_column(String(3))
    rate_date: Mapped[dt.date] = mapped_column(Date)
    rate_to_pln: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    # rate_date is the day asked for; this is the trading day the rate really comes from.
    trading_date: Mapped[dt.date] = mapped_column(Date)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class FundDataCache(Base):
    """Top holdings and sectors of a fund, or a "no data" marker. Global table: no user data."""

    __tablename__ = "fund_data_cache"

    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class CompanyCountryCache(Base):
    """Country of a company (NULL = the source does not know it). Global table: no user data."""

    __tablename__ = "company_country_cache"

    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    country: Mapped[str | None] = mapped_column(String(80))
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
