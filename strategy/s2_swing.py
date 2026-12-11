"""STRATEGI 2 – Makro- & swingvändningar på 4H, dag och vecka.

Samma tekniska regler som strategi 1 (svep → SMT → IFVG) på högre tidsramar, plus kontext som
vägs in före exekvering:
  * Optionsutgångar (OPEX månad/kvartal) – beräknas och kan backtestas.
  * Gamma Exposure, call/put-väggar och 0DTE-kluster – bara ögonblicksbild (framåt).
  * Geopolitiska katalysatorer i nyhetsflödet – bara framåt.
  * Kommande högvolatila makrohändelser (CPI/NFP/FOMC).
"""
from __future__ import annotations

import pandas as pd

from core.storage import Storage
from data_sources.events import days_to_opex, opex_dates
from .liquidity import NY, htf_levels, run_engine, trade_stats
from .s1_intraday import live_status

TF_PERIODS = {"4h": ["D", "W"], "1d": ["W", "M"], "1wk": ["M", "Q"]}


def htf_bars(store: Storage, symbol: str, tf: str) -> pd.DataFrame:
    if tf == "4h":
        b = store.get_bars(symbol, "60m")
        if b.empty:
            return b
        b = b.tz_convert(NY).resample("4h", offset="2h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        return b.tz_convert("UTC")
    px = store.get_prices(symbol)
    if px.empty:
        return px
    d = px[["open", "high", "low", "close", "volume"]].dropna(subset=["open", "high", "low", "close"])
    d.index = (pd.DatetimeIndex(d.index) + pd.Timedelta(hours=16)).tz_localize(NY).tz_convert("UTC")
    if tf == "1wk":
        d = d.tz_convert(NY).resample("W-FRI").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna().tz_convert("UTC")
    return d


class Strategi2Swing:
    name = "s2_swing"
    kind = "trade"
    description = "Swing 4H/D/W: svep av dags-/vecko-/månadsnivå, SMT, IFVG + OPEX/gamma/geopolitik"

    def __init__(self, params: dict, pairs: dict, train_fraction: float = 0.7, proxies: dict | None = None):
        self.p, self.pairs, self.train_fraction = params, pairs, train_fraction
        self.proxies = proxies or {}
        self.opex = opex_dates("2000-01-01")

    def _history_context(self, store: Storage, symbol: str) -> tuple[pd.Series, pd.Series]:
        """Sparad historik (byggs upp framåt): total GEX per dag för proxyn och antal allvarliga geo-rubriker per dag."""
        proxy = self.proxies.get(symbol)
        gex = store.get_daily_metric(proxy, "gex_total_gex_mdr") if proxy else pd.Series(dtype=float)
        geo = store.get_news("MARKNAD", limit=100000, impact="high")   # geopolitik/marknad med HIGH påverkan
        if geo.empty:
            return gex, pd.Series(dtype=float)
        d = pd.to_datetime(geo["published"], utc=True, errors="coerce").dt.tz_localize(None).dt.normalize()
        return gex, pd.Series(1, index=geo.index).groupby(d).sum()

    def evaluate(self, store: Storage, symbol: str) -> list[dict]:
        out = []
        ev = store.get_events(self.p.get("news_events", ["CPI", "NFP", "FOMC"]))
        for tf in self.p.get("timeframes", ["4h", "1d", "1wk"]):
            bars = htf_bars(store, symbol, tf)
            if len(bars) < 60:
                continue
            pair = self.pairs.get(symbol)
            pbars = htf_bars(store, pair, tf) if pair else None
            prm = {**self.p, **self.p.get(f"tf_{tf}", {})}
            per = TF_PERIODS[tf]
            lv = htf_levels(bars, per, int(prm.get("level_periods", 1)), ev if tf != "1wk" else None)
            plv = htf_levels(pbars, per, int(prm.get("level_periods", 1)), ev if tf != "1wk" else None) \
                if pbars is not None and not pbars.empty else None
            trades, pending = run_engine(bars, lv, pbars, plv, prm)
            win = int(self.p.get("opex_window_days", 3))
            gex_hist, geo_hist = self._history_context(store, symbol)
            for t in trades:
                d, q = days_to_opex(t.sweep_ts, self.opex)
                t.context = {"dagar_till_opex": d, "kvartals_opex": q, "nara_opex": abs(d) <= win}
                day = pd.Timestamp(t.sweep_ts).tz_localize(None).normalize()
                g = gex_hist[gex_hist.index <= day]
                if not g.empty and (day - g.index[-1]).days <= 5:      # gammaregim den dagen (om sparad)
                    t.context["gamma_positiv"] = bool(g.iloc[-1] > 0)
                if not geo_hist.empty:
                    t.context["geo_allvarliga_48h"] = int(geo_hist[(geo_hist.index >= day - pd.Timedelta(days=2))
                                                                   & (geo_hist.index <= day)].sum())
            split = bars.index[int(len(bars) * self.train_fraction)]
            st = trade_stats(trades, prm.get("risk_per_trade", 0.01), split)
            rp = prm.get("risk_per_trade", 0.01)
            st["med_opex_filter"] = trade_stats([t for t in trades if t.context.get("nara_opex")], rp)["alla"]
            # när gamma-/geohistorik har byggts upp framåt kan filtren utvärderas på riktigt
            st["positiv_gamma"] = trade_stats([t for t in trades if t.context.get("gamma_positiv") is True], rp)["alla"]
            st["negativ_gamma"] = trade_stats([t for t in trades if t.context.get("gamma_positiv") is False], rp)["alla"]
            st["forhojd_geopolitik"] = trade_stats([t for t in trades if t.context.get("geo_allvarliga_48h", 0)
                                                    >= int(self.p.get("geopolitics_threshold", 3))], rp)["alla"]
            out.append({"tidsram": tf, "par": pair, "historik_dagar": (bars.index[-1] - bars.index[0]).days,
                        "stats": st, "live": live_status(trades, pending, bars, int(prm.get("live_window_bars", 1))),
                        "senaste_affarer": [t.as_dict() for t in trades[-8:]],
                        "senaste_kurs": float(bars["close"].iloc[-1]), "data_till": str(bars.index[-1])})
        return out

    # ------------------------------------------------------------ kontext för live-beslut
    def context(self, store: Storage, symbol: str, price: float, proxies: dict) -> dict:
        now = pd.Timestamp.now(tz="UTC")
        d, q = days_to_opex(now, self.opex)
        ctx: dict = {"dagar_till_opex": d, "kvartals_opex": q,
                     "nara_opex": abs(d) <= int(self.p.get("opex_window_days", 3))}
        # gamma-nivåer från proxy (t.ex. QQQ för NQ), omskalade till instrumentets pris
        proxy = proxies.get(symbol)
        g = store.kv_get(f"gex:{proxy}") if proxy else None
        if g and g.get("spot"):
            k = price / g["spot"]
            scale = lambda x: None if x is None else round(x * k, 4)   # noqa: E731
            levels = {"call_wall": scale(g.get("call_wall")), "put_wall": scale(g.get("put_wall")),
                      "gamma_flip": scale(g.get("gamma_flip"))}
            near = [n for n, v in levels.items() if v and abs(v / price - 1) <= self.p.get("gex_proximity_pct", 0.005)]
            ctx.update(gamma_proxy=proxy, gamma_nivaer=levels, gamma_regim=g.get("regim"),
                       odte_kluster=[round(x["strike"] * k, 4) for x in g.get("odte_kluster", [])],
                       nara_gamma_niva=near)
        # geopolitik senaste X timmar
        geo = store.get_news("MARKNAD", limit=200, impact="high")
        if not geo.empty:
            geo["published"] = pd.to_datetime(geo["published"], utc=True, errors="coerce")
            recent = geo[geo["published"] >= now - pd.Timedelta(hours=int(self.p.get("geopolitics_hours", 48)))]
            high = recent
            ctx["geopolitik"] = {"antal_allvarliga": int(len(high)),
                                 "rubriker": high["title"].head(5).tolist(),
                                 "forhojd": len(high) >= int(self.p.get("geopolitics_threshold", 3))}
        # kommande makrohändelser
        ev = store.get_events()
        nxt = ev[(ev["ts"] >= now) & (ev["ts"] <= now + pd.Timedelta(days=3))]
        ctx["kommande_handelser"] = [f"{k} {t.tz_convert('Europe/Stockholm'):%a %d/%m %H:%M}"
                                     for k, t in zip(nxt["kind"], nxt["ts"])]
        return ctx
