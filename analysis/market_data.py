"""Gemensamma uppslag för agent 01, 03 och 05: makroserier och indikatorinstrument."""
from __future__ import annotations

import pandas as pd

from core.storage import Storage
from strategy.base import MarketContext

INDICATOR_SYMBOLS = ("^VIX", "DX-Y.NYB", "^GSPC", "^NDX", "^OMX")


def load_macro(store: Storage) -> dict[str, pd.Series]:
    meta = store.list_series()
    return {r.series_id: store.get_series(r.source, r.series_id) for r in meta.itertuples()}


def load_indicators(store: Storage) -> dict[str, pd.Series]:
    out = {}
    for sym in INDICATOR_SYMBOLS:
        px = store.get_prices(sym)
        if not px.empty:
            out[sym] = px["close"]
    return out


def market_context(store: Storage, symbol: str = "", kind: str = "",
                   macro: dict | None = None, indicators: dict | None = None) -> MarketContext:
    return MarketContext(macro=macro if macro is not None else load_macro(store),
                         indicators=indicators if indicators is not None else load_indicators(store),
                         symbol=symbol, kind=kind)


def close_of(px: pd.DataFrame) -> pd.Series:
    return px["adj_close"].fillna(px["close"]).astype(float)
