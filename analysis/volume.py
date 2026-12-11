"""Ovanlig volym.

* Dagsvolym:  dagens volym jämfört med snittet de senaste N dagarna (alla ~560 symboler).
* Intradag:   ackumulerad volym hittills idag jämfört med normal ackumulerad volym vid samma
              klockslag (relativ volym), samt enskilda 5-minutersstaplar med extrem volym.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def daily_volume_alert(px: pd.DataFrame, ratio: float, min_avg: float, lookback: int = 20) -> dict | None:
    v = px["volume"].dropna()
    if len(v) < lookback + 1:
        return None
    today, hist = float(v.iloc[-1]), v.iloc[-lookback - 1:-1]
    avg = float(hist.mean())
    if avg < min_avg or avg <= 0 or today <= 0:
        return None
    r = today / avg
    if r < ratio:
        return None
    chg = float(px["close"].iloc[-1] / px["close"].iloc[-2] - 1) if len(px) > 1 else 0.0
    return {"typ": "dagsvolym", "datum": v.index[-1].strftime("%Y-%m-%d"), "volym": today,
            "snitt": round(avg), "ganger_normalt": round(r, 1), "kursforandring": round(chg, 4)}


def intraday_volume_alerts(bars: pd.DataFrame, ratio: float, spike: float, lookback: int = 20,
                           tz: str = "America/New_York") -> list[dict]:
    if bars.empty or bars["volume"].fillna(0).sum() == 0:
        return []
    b = bars.copy()
    loc = b.index.tz_convert(tz)
    b["dag"] = (loc + pd.Timedelta(hours=6)).normalize()     # CME-handelsdag (18:00–17:00)
    b["slot"] = loc.hour * 60 + loc.minute
    days = sorted(b["dag"].unique())
    if len(days) < 5:
        return []
    today, prev = days[-1], days[-lookback - 1:-1]
    cur = b[b["dag"] == today]
    if cur.empty:
        return []
    hist = b[b["dag"].isin(prev)]
    out = []
    # relativ ackumulerad volym
    hist_cum = hist.groupby("dag")["volume"].cumsum()
    hist = hist.assign(cum=hist_cum)
    last_slot = cur["slot"].iloc[-1]
    normal_cum = hist[hist["slot"] == last_slot]["cum"].median()
    cum_now = float(cur["volume"].sum())
    if normal_cum and normal_cum > 0 and cum_now / normal_cum >= ratio:
        out.append({"typ": "relativ volym idag", "tid": str(cur.index[-1]), "volym": cum_now,
                    "normalt": round(float(normal_cum)), "ganger_normalt": round(cum_now / normal_cum, 1)})
    # enskild stapel
    last = cur.iloc[-1]
    normal_bar = hist[hist["slot"] == last_slot]["volume"].median()
    if normal_bar and normal_bar > 0 and last["volume"] / normal_bar >= spike:
        out.append({"typ": "volymspik 5 min", "tid": str(cur.index[-1]), "volym": float(last["volume"]),
                    "normalt": round(float(normal_bar)), "ganger_normalt": round(float(last["volume"] / normal_bar), 1),
                    "kursforandring": round(float(last["close"] / last["open"] - 1), 4)})
    return out
