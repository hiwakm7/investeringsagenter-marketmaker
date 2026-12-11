"""Optionsdata (Yahoo Finance via yfinance): Gamma Exposure-nivåer, 0DTE-kluster och ovanlig optionsaktivitet.

OBS – gratisdata har begränsningar:
* Bara ögonblicksbild (ingen historik) → GEX/flöden kan inte backtestas, bara följas framåt.
* Open interest uppdateras en gång per dag; volym är fördröjd ~15 min.
* Riktiga sweeps/blocks (enskilda affärer) kräver betald källa, t.ex. Unusual Whales, Polygon eller Cboe.
  Här approximeras de med kontrakt där dagens volym är stor i förhållande till open interest.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

try:
    import yfinance as yf  # type: ignore
except ImportError:  # pragma: no cover
    yf = None

SQ2PI = math.sqrt(2 * math.pi)


def _gamma(S: float, K: np.ndarray, T: float, iv: np.ndarray, r: float = 0.04) -> np.ndarray:
    T = max(T, 1 / 365 / 6.5)                    # minst ~1 handelstimme
    iv = np.clip(iv, 0.01, 5)
    d1 = (np.log(S / K) + (r + iv ** 2 / 2) * T) / (iv * math.sqrt(T))
    return np.exp(-d1 ** 2 / 2) / SQ2PI / (S * iv * math.sqrt(T))


def load_chains(symbol: str, max_expirations: int = 6) -> tuple[float, list[tuple[pd.Timestamp, pd.DataFrame, pd.DataFrame]]]:
    if yf is None:
        raise RuntimeError("yfinance krävs för optionsdata (pip install yfinance)")
    t = yf.Ticker(symbol)
    spot = float(t.history(period="5d")["Close"].iloc[-1])
    out = []
    for exp in list(t.options)[:max_expirations]:
        ch = t.option_chain(exp)
        out.append((pd.Timestamp(exp), ch.calls.copy(), ch.puts.copy()))
    return spot, out


def gamma_levels(spot: float, chains: list, today: pd.Timestamp | None = None) -> dict:
    """Beräknar GEX per lösenpris (handlarkonvention: köpta calls +, köpta puts −)."""
    today = (today or pd.Timestamp.today()).normalize()
    gex: dict[float, float] = {}
    zero_dte: dict[float, float] = {}
    for exp, calls, puts in chains:
        T = max((exp - today).days, 0) / 365
        for df, sign in ((calls, 1), (puts, -1)):
            df = df.dropna(subset=["strike"])
            oi = df["openInterest"].fillna(0).to_numpy(float)
            g = _gamma(spot, df["strike"].to_numpy(float), T, df["impliedVolatility"].fillna(0.3).to_numpy(float))
            val = sign * g * oi * 100 * spot ** 2 * 0.01
            for k, v, o in zip(df["strike"], val, oi):
                gex[float(k)] = gex.get(float(k), 0.0) + float(v)
                if (exp - today).days <= 1:
                    zero_dte[float(k)] = zero_dte.get(float(k), 0.0) + float(o)
    if not gex:
        return {}
    s = pd.Series(gex).sort_index()
    near = s[(s.index > spot * 0.85) & (s.index < spot * 1.15)]
    cum = near.cumsum()
    flip = None
    sign_change = np.where(np.diff(np.sign(cum.values)) != 0)[0]
    if len(sign_change):
        flip = float(cum.index[sign_change[np.argmin(np.abs(cum.index[sign_change] - spot))]])
    top0 = sorted(zero_dte.items(), key=lambda kv: -kv[1])[:3]
    return {
        "spot": spot,
        "total_gex_mdr": round(float(s.sum()) / 1e9, 3),
        "call_wall": float(near.idxmax()) if not near.empty else None,
        "put_wall": float(near.idxmin()) if not near.empty else None,
        "gamma_flip": flip,
        "odte_kluster": [{"strike": k, "open_interest": int(v)} for k, v in top0],
        "regim": "positiv gamma (dämpad volatilitet)" if s.sum() > 0 else "negativ gamma (förstärkt volatilitet)",
    }


def unusual_activity(spot: float, chains: list, vol_oi_ratio: float = 2.0, min_volume: int = 500,
                     block_premium: float = 250_000) -> dict:
    """Hittar kontrakt med ovanlig aktivitet och summerar riktningen (köp- vs säljoptionspremier)."""
    rows = []
    atm_call_iv = atm_put_iv = otm_put_iv = otm_call_iv = None
    for exp, calls, puts in chains:
        for df, typ in ((calls, "CALL"), (puts, "PUT")):
            df = df.fillna({"volume": 0, "openInterest": 0, "lastPrice": 0})
            prem = df["volume"] * df["lastPrice"] * 100
            hit = df[(df["volume"] >= min_volume) & (df["volume"] >= vol_oi_ratio * df["openInterest"].clip(lower=1))
                     | (prem >= block_premium)]
            for _, r in hit.iterrows():
                rows.append({"typ": typ, "forfall": exp.strftime("%Y-%m-%d"), "strike": float(r["strike"]),
                             "volym": int(r["volume"]), "oi": int(r["openInterest"]),
                             "premie_usd": float(r["volume"] * r["lastPrice"] * 100),
                             "iv": float(r.get("impliedVolatility", np.nan))})
        if atm_call_iv is None and len(calls) and len(puts):   # skevhet på närmaste förfall med likviditet
            c, p = calls.dropna(subset=["impliedVolatility"]), puts.dropna(subset=["impliedVolatility"])
            if len(c) and len(p):
                atm_call_iv = float(c.iloc[(c["strike"] - spot).abs().argmin()]["impliedVolatility"])
                atm_put_iv = float(p.iloc[(p["strike"] - spot).abs().argmin()]["impliedVolatility"])
                otm_put_iv = float(p.iloc[(p["strike"] - spot * 0.9).abs().argmin()]["impliedVolatility"])
                otm_call_iv = float(c.iloc[(c["strike"] - spot * 1.1).abs().argmin()]["impliedVolatility"])
    call_p = sum(r["premie_usd"] for r in rows if r["typ"] == "CALL")
    put_p = sum(r["premie_usd"] for r in rows if r["typ"] == "PUT")
    total = call_p + put_p
    net = (call_p - put_p) / total if total else 0.0
    skew = (otm_put_iv - otm_call_iv) if otm_put_iv is not None and otm_call_iv is not None else None
    return {
        "antal_ovanliga": len(rows), "call_premie_usd": round(call_p), "put_premie_usd": round(put_p),
        "nettoriktning": round(net, 3),            # +1 = bara köpoptioner, −1 = bara säljoptioner
        "riktning": "UPP" if net > 0.25 else "NED" if net < -0.25 else "NEUTRAL",
        "iv_skew_put_minus_call": None if skew is None else round(skew, 4),
        "atm_iv": None if atm_call_iv is None else round((atm_call_iv + atm_put_iv) / 2, 4),
        "storsta": sorted(rows, key=lambda r: -r["premie_usd"])[:8],
    }
