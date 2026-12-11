"""Aktualitetsrankning: hur mycket händer i varje ticker just nu (0–100) och varför.

Poängen är en summa av vikter i config [relevance], kapad vid 100. Den säger var det
händer något i data – inte vad som kommer att hända och inte vad som bör köpas.
"Idag" betyder de senaste 24 timmarna.
"""
from __future__ import annotations

import math

import pandas as pd

from analysis.market_data import close_of

DEFAULT_WEIGHTS = {
    "ny_signal": 40, "bevaka": 20,
    "volym_per_ganger": 10, "volym_max": 30,
    "high_nyhet": 15, "high_max": 30,
    "mid_nyhet": 5, "mid_max": 5,
    "rorelse_per_z": 5, "rorelse_max": 20,
    "insyn": 10, "insyn_stor": 20, "insyn_stor_grans": 1_000_000,
    "nara_niva": 10, "nara_niva_pct": 0.005,
    "s3_kandidat": 10,
}


def _sv(x: float, dec: int = 1) -> str:
    return ("−" if x < 0 else "") + f"{abs(x):.{dec}f}".replace(".", ",")


def _move_z(px: pd.DataFrame, lookback: int = 60) -> float | None:
    """Senaste dagsrörelsen i standardavvikelser av de föregående dagarnas avkastning (ingen framtidsläcka)."""
    if len(px) < lookback // 2 + 2:
        return None
    r = close_of(px).pct_change().dropna()
    if len(r) < 10:
        return None
    hist = r.iloc[-lookback - 1:-1]
    sd = float(hist.std())
    if not sd or not math.isfinite(sd):
        return None
    return float(r.iloc[-1] / sd)


def _levels_for(store, cfg, t: str, price: float | None) -> list[tuple[str, float]]:
    """Orörda likviditetsnivåer (strategi 1) och gammanivåer för en ticker."""
    out: list[tuple[str, float]] = []
    if price is None:
        return out
    from analysis.market_story import gamma_levels, s1_levels
    if t in (cfg.get_path("strategies.s1_intraday.instruments", []) or []):
        try:
            lv = s1_levels(store, cfg, t)
            out += [(l["namn"], l["pris"]) for l in lv.get("nivaer", [])]
            price = lv.get("senaste", price)
        except Exception:  # noqa: BLE001 – nivåer är bara ett av flera skäl
            pass
    g = gamma_levels(store, cfg, t, price)
    if not g:
        own = store.kv_get(f"gex:{t}")
        if own and own.get("spot"):
            g = {k: own.get(k) for k in ("call_wall", "put_wall", "gamma_flip")}
    out += [(k.replace("_", " "), v) for k, v in g.items() if k in ("call_wall", "put_wall", "gamma_flip") and v]
    return out


def compute_relevance(store, universe, bus, now: pd.Timestamp | None = None) -> dict:
    cfg = universe.cfg
    w = {**DEFAULT_WEIGHTS, **(cfg.get_path("relevance", {}) or {})}
    now = pd.Timestamp(now or pd.Timestamp.now(tz="UTC"))
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    day_ago = now - pd.Timedelta(hours=24)
    tickers = list(dict.fromkeys(list(universe.instruments) + list(universe.stocks())))
    instr = set(universe.instruments)
    pts: dict[str, list[tuple[float, str]]] = {t: [] for t in tickers}

    def add(t: str, p: float, why: str) -> None:
        if t in pts and p > 0:
            pts[t].append((p, why))

    # signaler (senaste förslag + riskmanagerns granskning)
    sig = bus.latest("signal.proposal")
    risk = bus.latest("risk.review")
    rv = {(r["ticker"], r.get("strategi"), r.get("tidsram")): r
          for r in (risk.payload.get("signalgranskning", []) if risk else [])}
    got_sig, got_watch = set(), set()
    for s in (sig.payload.get("signals", []) if sig else []):
        r = rv.get((s["ticker"], s.get("strategi"), s.get("tidsram")), {})
        if (s.get("status") == "NY SIGNAL" and r.get("beslut") == "GODKÄND"
                and r.get("slutligt_forslag") in ("KÖP", "SÄLJ")) and s["ticker"] not in got_sig:
            got_sig.add(s["ticker"])
            add(s["ticker"], w["ny_signal"], "Signal")
        elif s.get("status") == "BEVAKA" and s["ticker"] not in got_watch:
            got_watch.add(s["ticker"])
            add(s["ticker"], w["bevaka"], "BEVAKA")
    for t in (sig.payload.get("s3_kandidater", []) if sig else []):
        add(t, w["s3_kandidat"], "S3-kandidat")

    # volymlarm senaste 24 h (högsta multipeln per ticker)
    vol: dict[str, float] = {}
    for m in bus.recent("volume.alert", since=day_ago.isoformat(timespec="seconds"), limit=200):
        for a in m.payload.get("larm", []):
            g = a.get("ganger_normalt")
            if g is not None and math.isfinite(float(g)):
                vol[a["ticker"]] = max(vol.get(a["ticker"], 0.0), float(g))
    for t, g in vol.items():
        add(t, min(w["volym_max"], w["volym_per_ganger"] * g), f"Volym {_sv(g)}×")

    # nyheter senaste 24 h
    news = store.get_news(limit=2000, impact=["high", "mid"], since=day_ago.strftime("%Y-%m-%dT%H:%M:%S"))
    if not news.empty:
        for t, g in news.groupby("ticker"):
            nh, nm = int((g["impact"] == "high").sum()), int((g["impact"] == "mid").sum())
            if nh:
                add(t, min(w["high_max"], w["high_nyhet"] * nh), "HIGH-nyhet" + (f" ×{nh}" if nh > 1 else ""))
            if nm:
                add(t, min(w["mid_max"], w["mid_nyhet"] * nm), "MID-nyhet" + (f" ×{nm}" if nm > 1 else ""))

    # insynsaffärer senaste 7 dagar
    ins = store.get_insider(since=(now - pd.Timedelta(days=7)).strftime("%Y-%m-%d"))
    if not ins.empty:
        for t, g in ins.groupby("ticker"):
            big = float(g["varde"].abs().max() or 0)
            if big >= w["insyn_stor_grans"]:
                add(t, w["insyn_stor"], f"Insyn {_sv(big / 1e6)} M")
            else:
                add(t, w["insyn"], "Insyn")

    # dagsrörelse i standardavvikelser + närhet till nivåer
    names = {}
    for t in tickers:
        px = store.get_prices(t)
        names[t] = "" if universe.name(t) == t else universe.name(t)
        z = _move_z(px) if not px.empty else None
        if z is not None and abs(z) >= 1:
            add(t, min(w["rorelse_max"], w["rorelse_per_z"] * abs(z)), f"Rörelse {_sv(z)}σ")
        if t in instr or store.kv_get(f"gex:{t}"):
            price = float(close_of(px).iloc[-1]) if not px.empty else None
            near = [n for n, v in _levels_for(store, cfg, t, price) if price and abs(v / price - 1) <= w["nara_niva_pct"]]
            if near:
                add(t, w["nara_niva"], "Nära nivå")

    rows = []
    for t, p in pts.items():
        score = float(min(100.0, sum(x for x, _ in p)))
        rows.append({"ticker": t, "namn": names.get(t, ""), "poang": round(score, 1),
                     "skal": [why for _, why in sorted(p, key=lambda x: -x[0])], "huvudinstrument": t in instr})
    rows.sort(key=lambda r: (-r["poang"], not r["huvudinstrument"], r["ticker"]))
    return {"ts": now.isoformat(timespec="seconds"), "rankning": rows,
            "vikter": {k: v for k, v in w.items()}, "fonster": "senaste 24 timmarna (insyn: 7 dagar)"}


__all__ = ["compute_relevance", "DEFAULT_WEIGHTS"]
