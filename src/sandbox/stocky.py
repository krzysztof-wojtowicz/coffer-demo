"""The helper module the analyst's programs import: `from stocky import data, chart`.

Amounts here are floats and are for drawing only; the numbers in Stocky's text come from the
app's tools (presentation-only exception to the money rules).
"""

import io
from types import SimpleNamespace

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import FuncFormatter

# Night-ledger palette of the app (first colour is the accent).
COLORS = ["#d9a441", "#5fb3a1", "#7a8cd6", "#d66f6f", "#9b7ed0", "#8fb85a", "#c98a5e", "#6aa6c9"]
MONTHS_PL = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]
BG, FG, GRID = "#14161c", "#e8e3d6", "#2c303a"

_tables: dict = {}
_png: bytes | None = None


def load(raw: dict) -> None:
    """Turns the JSON the app sends into DataFrames (called by the runner)."""
    tx = pd.DataFrame(raw["transactions"], columns=["date", "amount", "category", "in_budget", "description"])
    tx["date"] = pd.to_datetime(tx["date"])
    tx["amount"] = tx["amount"].astype(float)
    tx["month"] = tx["date"].dt.strftime("%Y-%m")
    _tables["transactions"] = tx
    _tables["monthly"] = pd.DataFrame(
        raw["monthly"], columns=["month", "income", "expenses", "balance", "surplus"]
    ).astype({"income": float, "expenses": float, "balance": float, "surplus": float})
    hold = pd.DataFrame(
        raw["holdings"], columns=["name", "symbol", "asset_class", "quantity", "value", "cost"]
    )
    _tables["holdings"] = hold.astype({"quantity": float, "value": float, "cost": float})
    _tables["fx"] = pd.DataFrame(raw["fx"], columns=["currency", "rate"]).astype({"rate": float})
    plt.rcParams.update(
        {
            "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG,
            "axes.edgecolor": GRID, "axes.labelcolor": FG, "text.color": FG,
            "xtick.color": FG, "ytick.color": FG, "axes.grid": True, "grid.color": GRID,
            "axes.prop_cycle": plt.cycler(color=COLORS), "font.family": "DejaVu Sans",
            "figure.figsize": (8, 4.5), "figure.dpi": 100, "legend.facecolor": BG,
            "legend.edgecolor": GRID,
        }
    )  # fmt: skip


def _zl(value: float, _pos: int) -> str:
    return f"{value:,.0f} zł".replace(",", " ")


def _frame(df, x, y, title, ylabel, money):
    ys = [y] if isinstance(y, str) else list(y)
    fig, ax = plt.subplots()
    if money:
        ax.yaxis.set_major_formatter(FuncFormatter(_zl))
    ax.set_title(title or "")
    ax.set_ylabel(ylabel or "")
    return fig, ax, ys


def _finish(ax, ys):
    if len(ys) > 1:
        ax.legend()
    ax.figure.autofmt_xdate()
    ax.figure.tight_layout()


def _labels(df, x):
    """Month strings like 2026-03 become 'mar 2026'; other values stay as they are."""
    v = df[x]
    if v.dtype == object and v.str.fullmatch(r"\d{4}-\d{2}").all():
        return [f"{MONTHS_PL[int(s[5:]) - 1]} {s[:4]}" for s in v]
    return v


def line(df, x, y, title=None, ylabel=None, money=True):
    """Line chart of column(s) `y` against column `x`."""
    fig, ax, ys = _frame(df, x, y, title, ylabel, money)
    for col in ys:
        ax.plot(_labels(df, x), df[col], marker="o", ms=3, label=col)
    _finish(ax, ys)


def bar(df, x, y, title=None, ylabel=None, money=True):
    """Grouped bars of column(s) `y` for each value of `x`."""
    fig, ax, ys = _frame(df, x, y, title, ylabel, money)
    labels = [str(v) for v in _labels(df, x)]
    w = 0.8 / len(ys)
    for i, col in enumerate(ys):
        ax.bar([j + i * w for j in range(len(df))], df[col], w, label=col)
    ax.set_xticks([j + 0.4 - w / 2 for j in range(len(df))], labels)
    _finish(ax, ys)


def stacked(df, x, y, title=None, ylabel=None, money=True):
    """Stacked bars: `y` is a list of columns."""
    fig, ax, ys = _frame(df, x, y, title, ylabel, money)
    labels = [str(v) for v in _labels(df, x)]
    bottom = pd.Series(0.0, index=df.index)
    for col in ys:
        ax.bar(labels, df[col], bottom=bottom, label=col)
        bottom = bottom + df[col]
    _finish(ax, ys)


def scatter(df, x, y, title=None, ylabel=None, money=True):
    """Scatter plot of column `y` against column `x`."""
    fig, ax, ys = _frame(df, x, y, title, ylabel, money)
    ax.scatter(df[x], df[ys[0]], s=14)
    _finish(ax, ys)


def pie(df, labels, values, title=None, ylabel=None, money=True):
    """Pie chart: column `labels` are the slices, column `values` their sizes."""
    fig, ax = plt.subplots()
    ax.set_title(title or "")
    ax.pie(df[values].abs(), labels=df[labels], autopct="%1.0f%%", colors=COLORS,
           textprops={"color": FG}, wedgeprops={"edgecolor": BG})  # fmt: skip
    ax.grid(False)
    fig.tight_layout()


def save() -> None:
    """Optional: the runner saves the current figure itself when the program ends."""
    global _png
    if plt.get_fignums():
        buf = io.BytesIO()
        plt.savefig(buf, format="png")
        _png = buf.getvalue()


def _table(name: str):
    return lambda: _tables[name].copy()


# data.transactions() etc. return a fresh DataFrame each time.
data = SimpleNamespace(**{n: _table(n) for n in ("transactions", "monthly", "holdings", "fx")})
chart = SimpleNamespace(line=line, bar=bar, stacked=stacked, scatter=scatter, pie=pie, save=save)
