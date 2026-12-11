"""STRATEGI 1 – Intradag: likviditetssvep + SMT-divergens + IFVG-trigger.

Nivåer: sessions-high/low (Asien, London, New York), PDH/PDL, nyhetsnivåer (CPI/NFP/FOMC).
Tidsram för analys/exekvering: config [strategies.s1_intraday].timeframe (standard 5m).
"""
from __future__ import annotations

import pandas as pd

from core.storage import Storage
from .liquidity import intraday_levels, run_engine, trade_stats


def live_status(trades, pending, bars: pd.DataFrame, window: int) -> dict:
    """Översätter motorns resultat till dagens läge för instrumentet."""
    if bars.empty:
        return {"action": "BEHÅLL", "status": "INGEN DATA"}
    recent = bars.index[-window] if len(bars) >= window else bars.index[0]
    open_tr = [t for t in trades if t.exit is None]
    if open_tr:
        t = open_tr[-1]
        fresh = t.entry_ts >= recent
        return {"action": ("KÖP" if t.direction > 0 else "SÄLJ") if fresh else "BEHÅLL",
                "status": "NY SIGNAL" if fresh else "ÖPPEN POSITION",
                "riktning": "LÅNG" if t.direction > 0 else "KORT",
                "entry": round(t.entry, 6), "stop": round(t.stop, 6), "mal": round(t.target, 6),
                "signaltid": str(t.entry_ts), "niva": t.level, "smt": t.smt,
                "fvg": [round(x, 6) for x in t.fvg]}
    if pending:
        s = pending[-1]
        return {"action": "BEHÅLL", "status": "BEVAKA",
                "riktning": "LÅNG" if s.direction > 0 else "KORT",
                "niva": s.level.name, "svept": str(s.sweep_ts), "smt": s.smt,
                "trigger": (f"stängning med hela kroppen {'över' if s.direction > 0 else 'under'} "
                            f"{(s.fvg[1] if s.direction > 0 else s.fvg[0]):.6g}")}
    return {"action": "BEHÅLL", "status": "INGEN SETUP"}


class Strategi1Intraday:
    name = "s1_intraday"
    kind = "trade"
    description = "Intradag: svep av sessions-/dags-/nyhetsnivå med veke, SMT-divergens, IFVG-entry"

    def __init__(self, params: dict, pairs: dict, train_fraction: float = 0.7):
        self.p, self.pairs, self.train_fraction = params, pairs, train_fraction

    def evaluate(self, store: Storage, symbol: str) -> dict | None:
        tf = self.p.get("timeframe", "5m")
        bars = store.get_bars(symbol, tf)
        if len(bars) < 300:
            return None
        pair = self.pairs.get(symbol)
        pbars = store.get_bars(pair, tf) if pair else None
        ev = store.get_events(self.p.get("news_events", ["CPI", "NFP", "FOMC"]))
        lv = intraday_levels(bars, self.p, ev)
        plv = intraday_levels(pbars, self.p, ev) if pbars is not None and not pbars.empty else None
        trades, pending = run_engine(bars, lv, pbars, plv, self.p)
        split = bars.index[int(len(bars) * self.train_fraction)]
        st = trade_stats(trades, self.p.get("risk_per_trade", 0.005), split)
        return {"tidsram": tf, "par": pair, "historik_dagar": (bars.index[-1] - bars.index[0]).days,
                "stats": st, "live": live_status(trades, pending, bars, int(self.p.get("live_window_bars", 2))),
                "senaste_affarer": [t.as_dict() for t in trades[-10:]],
                "senaste_kurs": float(bars["close"].iloc[-1]), "data_till": str(bars.index[-1])}
