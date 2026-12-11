"""EXEMPELSTRATEGI – platshållare tills du lagt in din egen strategi.

Trendföljning: lång när kort glidande medelvärde > långt. Valfritt riskfilter som halverar
exponeringen när VIX är högt eller den amerikanska räntekurvan är inverterad.
"""
from __future__ import annotations

import pandas as pd

from analysis.indicators import sma
from .base import MarketContext, Strategy


class ExempelSMA(Strategy):
    name = "exempel_sma"
    description = "Glidande medelvärden (trend) + makro-/VIX-filter. Byt mot din strategi."

    def _filters(self, idx: pd.DatetimeIndex, mctx: MarketContext) -> pd.Series:
        f = pd.Series(1.0, index=idx)
        if not self.params.get("use_macro_filter", True):
            return f
        vix = mctx.indicators.get("^VIX")
        if vix is not None and not vix.empty:
            f[vix.reindex(idx).ffill() > self.params.get("vix_limit", 30)] *= 0.5
        curve = mctx.macro.get("T10Y2Y")
        if curve is not None and not curve.empty:
            f[curve.reindex(idx).ffill() < 0] *= 0.5
        return f

    def generate_positions(self, px: pd.DataFrame, mctx: MarketContext) -> pd.Series:
        c = px["adj_close"].fillna(px["close"])
        fast, slow = sma(c, self.params.get("fast", 50)), sma(c, self.params.get("slow", 200))
        trend = (fast > slow).astype(float).where(slow.notna(), 0.0)
        return (trend * self._filters(c.index, mctx)).rename("position")

    def explain(self, px: pd.DataFrame, mctx: MarketContext) -> list[str]:
        c = px["adj_close"].fillna(px["close"])
        f, s = self.params.get("fast", 50), self.params.get("slow", 200)
        a, b = sma(c, f).iloc[-1], sma(c, s).iloc[-1]
        out = [f"SMA{f} {'över' if a > b else 'under'} SMA{s} ({a:.2f} mot {b:.2f})"]
        filt = self._filters(c.index[-1:], mctx).iloc[-1]
        if filt < 1:
            out.append(f"Riskfilter aktivt (VIX högt och/eller inverterad räntekurva): exponering x{filt:g}")
        return out
