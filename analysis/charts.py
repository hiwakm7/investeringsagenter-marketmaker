"""Diagram som agent 03 skapar och agent 00 bäddar in i rapporterna."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from .indicators import sma  # noqa: E402

BLUE, ORANGE, GREEN, GREY, RED = "#2a6fdb", "#e8833a", "#2e9e6a", "#8a8f98", "#d64545"
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.alpha": 0.25, "font.size": 9})


def _save(fig, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def price_chart(ticker: str, px: pd.DataFrame, path: Path, years: int = 3) -> str:
    c = px["adj_close"].fillna(px["close"])
    start = c.index[-1] - pd.DateOffset(years=years)
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.plot(c[c.index >= start], color=BLUE, lw=1.4, label="Kurs")
    ax.plot(sma(c, 50)[c.index >= start], color=ORANGE, lw=1, label="SMA 50")
    ax.plot(sma(c, 200)[c.index >= start], color=GREY, lw=1, label="SMA 200")
    ax.set_title(f"{ticker} – kurs och glidande medelvärden")
    ax.legend(loc="upper left", frameon=False)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    return _save(fig, path)


def multi_line(series: dict[str, pd.Series], title: str, path: Path, ylabel: str = "",
               years: int = 15) -> str:
    fig, ax = plt.subplots(figsize=(8, 3.6))
    colors = [BLUE, ORANGE, GREEN, GREY, RED]
    for (label, s), col in zip(series.items(), colors):
        s = s.dropna()
        if s.empty:
            continue
        s = s[s.index >= s.index[-1] - pd.DateOffset(years=years)]
        ax.plot(s, label=label, color=col, lw=1.3, drawstyle="steps-post" if "styr" in label.lower() else None)
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    ax.legend(loc="upper left", frameon=False)
    ax.axhline(0, color="black", lw=0.6)
    return _save(fig, path)


def forecast_chart(hist: pd.Series, fc: pd.DataFrame, title: str, path: Path, years: int = 8) -> str:
    hist = hist[hist.index >= hist.index[-1] - pd.DateOffset(years=years)]
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.plot(hist, color=BLUE, lw=1.4, label="Utfall")
    ax.plot(fc["prognos"], color=ORANGE, lw=1.4, ls="--", label="Prognos")
    ax.fill_between(fc.index, fc["lag_80"], fc["hog_80"], color=ORANGE, alpha=0.2, label="80 % intervall")
    ax.set_title(title)
    ax.legend(loc="upper left", frameon=False)
    return _save(fig, path)


def yield_curve_chart(curves: dict[str, dict[str, float]], title: str, path: Path) -> str:
    fig, ax = plt.subplots(figsize=(6, 3.4))
    for (label, pts), col in zip(curves.items(), [BLUE, GREY, ORANGE]):
        if pts:
            ax.plot(list(pts.keys()), list(pts.values()), marker="o", color=col, label=label)
    ax.set_title(title)
    ax.set_ylabel("%")
    ax.legend(frameon=False)
    return _save(fig, path)


def equity_chart(equity: pd.Series, bench: pd.Series, title: str, path: Path,
                 split: pd.Timestamp | None = None) -> str:
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.plot(equity, color=BLUE, lw=1.4, label="Strategi")
    ax.plot(bench, color=GREY, lw=1.1, label="Köp & behåll")
    if split is not None:
        ax.axvline(split, color=RED, lw=1, ls=":", label="Start out-of-sample")
    ax.set_title(title)
    ax.legend(loc="upper left", frameon=False)
    return _save(fig, path)
