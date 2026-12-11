"""Backtestmotor.

* Positionen förskjuts en dag: signal vid stängning dag t -> handel till kurs dag t+1.
* Courtage och slippage dras vid varje positionsändring.
* Resultat delas i in-sample (IS) och out-of-sample (OOS) för att avslöja överanpassning.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class BacktestResult:
    equity: pd.Series
    benchmark: pd.Series
    positions: pd.Series
    trades: pd.DataFrame
    metrics: dict
    metrics_is: dict
    metrics_oos: dict
    split_date: pd.Timestamp | None


def _periods_per_year(idx: pd.DatetimeIndex) -> float:
    if len(idx) < 3:
        return 252.0
    days = (idx[-1] - idx[0]).days or 1
    return len(idx) / days * 365.25          # 252 för aktier, ~365 för bitcoin


def compute_metrics(ret: pd.Series, pos: pd.Series | None = None, rf: pd.Series | None = None,
                    n_trades: int | None = None, trade_pnl: pd.Series | None = None) -> dict:
    ret = ret.dropna()
    if len(ret) < 20:
        return {"varning": "för kort period"}
    ppy = _periods_per_year(ret.index)
    eq = (1 + ret).cumprod()
    years = len(ret) / ppy
    rf_d = (rf.reindex(ret.index).ffill().fillna(0) / 100 / ppy) if rf is not None else 0.0
    ex = ret - rf_d
    sd = ex.std()
    down = ex[ex < 0].std()
    dd = eq / eq.cummax() - 1
    cagr = eq.iloc[-1] ** (1 / years) - 1 if years > 0 and eq.iloc[-1] > 0 else -1.0
    m = {
        "total_avkastning": float(eq.iloc[-1] - 1),
        "cagr": float(cagr),
        "volatilitet": float(ret.std() * np.sqrt(ppy)),
        "sharpe": float(ex.mean() / sd * np.sqrt(ppy)) if sd > 0 else 0.0,
        "sortino": float(ex.mean() / down * np.sqrt(ppy)) if down and down > 0 else 0.0,
        "max_drawdown": float(dd.min()),
        "calmar": float(cagr / abs(dd.min())) if dd.min() < 0 else 0.0,
        "ar": round(float(years), 1),
    }
    if pos is not None:
        m["exponering"] = float((pos.reindex(ret.index).fillna(0) != 0).mean())
    if n_trades is not None:
        m["antal_affarer"] = int(n_trades)
    if trade_pnl is not None and len(trade_pnl):
        m["traffsakerhet"] = float((trade_pnl > 0).mean())
        wins, losses = trade_pnl[trade_pnl > 0].sum(), -trade_pnl[trade_pnl < 0].sum()
        m["profit_factor"] = float(wins / losses) if losses > 0 else float("inf")
    return m


def _round_trips(pos: pd.Series, ret: pd.Series) -> pd.DataFrame:
    """Identifierar affärer (in -> ut) och deras resultat."""
    rows, entry, acc = [], None, 1.0
    for d, p in pos.items():
        if entry is None and p != 0:
            entry, acc = d, 1.0
        if entry is not None:
            acc *= 1 + ret.get(d, 0.0)
            if p == 0:
                rows.append({"in": entry, "ut": d, "resultat": acc - 1})
                entry = None
    if entry is not None:
        rows.append({"in": entry, "ut": None, "resultat": acc - 1})
    return pd.DataFrame(rows)


def run_backtest(px: pd.DataFrame, target: pd.Series, commission: float = 0.0005,
                 slippage: float = 0.0005, train_fraction: float = 0.7,
                 rf: pd.Series | None = None) -> BacktestResult:
    close = px["adj_close"].fillna(px["close"]).astype(float)
    asset_ret = close.pct_change().fillna(0.0)
    target = target.reindex(close.index).fillna(0.0).clip(-1, 1)
    pos = target.shift(1).fillna(0.0)            # <- ingen framtidsläcka
    turnover = pos.diff().abs().fillna(pos.abs())
    strat_ret = pos * asset_ret - turnover * (commission + slippage)

    trades = _round_trips(pos, strat_ret)
    n_trades = int((turnover > 0).sum())
    split = close.index[int(len(close) * train_fraction)] if len(close) > 50 else None
    pnl = trades["resultat"] if len(trades) else pd.Series(dtype=float)

    def seg(mask):
        r = strat_ret[mask]
        return compute_metrics(r, pos[mask], rf, int((turnover[mask] > 0).sum()))

    return BacktestResult(
        equity=(1 + strat_ret).cumprod(), benchmark=(1 + asset_ret).cumprod(),
        positions=pos, trades=trades,
        metrics={**compute_metrics(strat_ret, pos, rf, n_trades, pnl),
                 "kop_och_behall": compute_metrics(asset_ret, rf=rf)},
        metrics_is=seg(strat_ret.index < split) if split is not None else {},
        metrics_oos=seg(strat_ret.index >= split) if split is not None else {},
        split_date=split)
