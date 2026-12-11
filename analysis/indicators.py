"""Tekniska indikatorer, makroberäkningar och enkla prognosmodeller."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def drawdown(s: pd.Series) -> pd.Series:
    return s / s.cummax() - 1


def ann_vol(returns: pd.Series, window: int | None = None) -> float | pd.Series:
    if window:
        return returns.rolling(window).std() * np.sqrt(TRADING_DAYS)
    return float(returns.std() * np.sqrt(TRADING_DAYS))


def period_return(s: pd.Series, days: int) -> float | None:
    if len(s) <= days:
        return None
    return float(s.iloc[-1] / s.iloc[-1 - days] - 1)


def yoy(s: pd.Series) -> pd.Series:
    """Årsförändring i procent för en månadsserie (t.ex. KPI-index -> inflation)."""
    m = s.resample("MS").last()
    return (m / m.shift(12) - 1) * 100


def to_monthly(s: pd.Series) -> pd.Series:
    return s.resample("MS").mean().dropna()


# ---------------------------------------------------------------- prognoser
def holt_forecast(s: pd.Series, steps: int = 6, alpha: float = 0.5, beta: float = 0.2,
                  damping: float = 0.9) -> pd.DataFrame:
    """Dämpad Holt (trend-exponentiell utjämning). Returnerar prognos + 80 %-intervall.

    Medvetet enkel och transparent – ingen 'svart låda'. Intervallen bygger på
    historiska ettstegsfel och växer med horisonten.
    """
    s = s.dropna()
    if len(s) < 12:
        raise ValueError("För kort serie för prognos")
    level, trend = s.iloc[0], s.iloc[1] - s.iloc[0]
    errors = []
    for y in s.iloc[1:]:
        pred = level + damping * trend
        errors.append(y - pred)
        new_level = alpha * y + (1 - alpha) * pred
        trend = beta * (new_level - level) + (1 - beta) * damping * trend
        level = new_level
    sigma = float(np.std(errors[-60:]))
    freq = pd.infer_freq(s.index[-24:]) or "MS"
    idx = pd.date_range(s.index[-1], periods=steps + 1, freq=freq)[1:]
    fc, lo, hi = [], [], []
    cum = 0.0
    for h in range(1, steps + 1):
        cum += damping ** h
        f = level + cum * trend
        w = 1.2816 * sigma * np.sqrt(h)
        fc.append(f); lo.append(f - w); hi.append(f + w)
    return pd.DataFrame({"prognos": fc, "lag_80": lo, "hog_80": hi}, index=idx)


def price_cone(close: pd.Series, horizon_days: int = 63, lookback: int = 252) -> dict:
    """Statistiskt kursintervall (log-normal) baserat på historisk volatilitet.
    Detta är ett osäkerhetsintervall, INTE en kursprognos."""
    r = np.log(close).diff().dropna().iloc[-lookback:]
    mu, sd = r.mean(), r.std()
    last = float(close.iloc[-1])
    h = horizon_days
    q = {p: last * float(np.exp(mu * h + z * sd * np.sqrt(h)))
         for p, z in {"p05": -1.645, "p50": 0.0, "p95": 1.645}.items()}
    return {"horisont_dagar": h, "senaste": last, **q}
