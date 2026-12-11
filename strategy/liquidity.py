"""Likviditetsmotor – gemensam för strategi 1 (intradag) och strategi 2 (4H/D/W).

Regler (exakt enligt strategibeskrivningen):
  1. Likviditetsnivåer: sessions-high/low (Asien, London, New York), föregående dags high/low
     (PDH/PDL) och high/low kring högvolatila nyheter (CPI, NFP, FOMC). På högre tidsramar
     används föregående dag/vecka/månad/kvartal.
  2. Svep: priset passerar nivån med en VEKE men candle-kroppen får inte stänga bortom nivån.
     Stänger kroppen bortom nivån är nivån bruten och setupen ogiltig.
  3. SMT-divergens: när tillgång A sveper sin high (low) ska den korrelerade tillgången B
     misslyckas med att nå sin motsvarande high (low).
  4. IFVG-trigger: efter svep + divergens tas position när en candle stänger med HELA kroppen
     bortom ett befintligt FVG som bildades i rörelsen mot nivån (under ett bullish FVG = sälj,
     över ett bearish FVG = köp).
  Stopp, mål och tidsgräns finns inte i beskrivningen – standardvärden ligger i config och kan ändras.

All logik använder bara avslutade staplar fram till och med stapel i (ingen framtidsläcka).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

NY = "America/New_York"


@dataclass
class Level:
    name: str            # t.ex. "london_high", "pdh", "cpi_low", "pwh"
    period: str          # identifierar perioden, används för att hitta motsvarande nivå hos SMT-paret
    side: str            # "high" | "low"
    price: float
    active_from: pd.Timestamp
    expires: pd.Timestamp
    consumed: bool = False

    @property
    def key(self) -> str:
        return f"{self.name}|{self.period}"


@dataclass
class Setup:
    direction: int               # +1 köp, −1 sälj
    level: Level
    sweep_i: int
    sweep_ts: pd.Timestamp
    extreme: float               # vekens yttersta punkt
    fvg: tuple[float, float]     # (botten, topp)
    fvg_ts: pd.Timestamp
    smt: str


@dataclass
class Trade:
    direction: int
    entry_ts: pd.Timestamp
    entry: float
    stop: float
    target: float
    level: str
    smt: str
    fvg: tuple[float, float]
    sweep_ts: pd.Timestamp
    exit_ts: pd.Timestamp | None = None
    exit: float | None = None
    exit_reason: str = ""
    r: float | None = None
    context: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("direction", "entry", "stop", "target", "level", "smt",
                                           "exit", "exit_reason", "r")}
        d.update(entry_ts=str(self.entry_ts), exit_ts=str(self.exit_ts) if self.exit_ts is not None else None,
                 sweep_ts=str(self.sweep_ts), fvg=[round(x, 6) for x in self.fvg], context=self.context)
        return d


# ============================================================ nivåer
def _bar_delta(idx: pd.DatetimeIndex) -> pd.Timedelta:
    return pd.Series(idx).diff().median() if len(idx) > 2 else pd.Timedelta(minutes=5)


def _trading_day(ny_idx: pd.DatetimeIndex) -> pd.Index:
    """CME-handelsdag börjar 18:00 New York-tid föregående kalenderdag."""
    return (ny_idx + pd.Timedelta(hours=6)).normalize().tz_localize(None)


def _in_window(ny_idx: pd.DatetimeIndex, start: str, end: str) -> np.ndarray:
    t = ny_idx.hour * 60 + ny_idx.minute
    s = int(start[:2]) * 60 + int(start[3:])
    e = int(end[:2]) * 60 + int(end[3:])
    return (t >= s) & (t < e) if s < e else (t >= s) | (t < e)


def intraday_levels(bars: pd.DataFrame, cfg: dict, events: pd.DataFrame | None = None) -> list[Level]:
    if bars.empty:
        return []
    step = _bar_delta(bars.index)
    ny = bars.index.tz_convert(NY)
    tday = _trading_day(ny)
    days = pd.Index(sorted(set(tday)))
    day_start = {d: bars.index[tday == d][0] for d in days}
    far = bars.index[-1] + pd.Timedelta(days=30)

    def expiry(d, n):
        j = days.get_loc(d) + 1 + n
        return day_start[days[j]] if j < len(days) else far

    keep = int(cfg.get("level_days", 1))
    out: list[Level] = []
    # sessionsnivåer
    for sname, (s, e) in cfg.get("sessions", {}).items():
        mask = _in_window(ny, s, e)
        if not mask.any():
            continue
        sub = bars[mask]
        for d, g in sub.groupby(tday[mask]):
            end_ts = g.index[-1] + step
            for side, price in (("high", g["high"].max()), ("low", g["low"].min())):
                out.append(Level(f"{sname}_{side}", str(d.date()), side, float(price), end_ts, expiry(d, keep)))
    # föregående dags high/low
    if cfg.get("use_pdh_pdl", True):
        for d, g in bars.groupby(tday):
            for side, name, price in (("high", "pdh", g["high"].max()), ("low", "pdl", g["low"].min())):
                out.append(Level(name, str(d.date()), side, float(price), g.index[-1] + step, expiry(d, keep)))
    # nyhetsnivåer
    if events is not None and not events.empty and cfg.get("use_news_levels", True):
        win = pd.Timedelta(minutes=int(cfg.get("news_window_minutes", 15)))
        for kind, ts in zip(events["kind"], events["ts"]):
            g = bars[(bars.index >= ts) & (bars.index < ts + win)]
            if g.empty:
                continue
            d = _trading_day(g.index[:1].tz_convert(NY))[0]
            for side, price in (("high", g["high"].max()), ("low", g["low"].min())):
                out.append(Level(f"{kind.lower()}_{side}", str(ts), side, float(price), g.index[-1] + step,
                                 expiry(d, keep) if d in day_start else far))
    return sorted(out, key=lambda l: l.active_from)


PERIOD_NAMES = {"D": "pd", "W": "pw", "M": "pm", "Q": "pq"}


def htf_levels(bars: pd.DataFrame, periods: list[str], keep: int = 1,
               events: pd.DataFrame | None = None) -> list[Level]:
    """Föregående dags/veckas/månads/kvartals high/low för 4H/D/W-staplar + nyhetsstaplar."""
    if bars.empty:
        return []
    step = _bar_delta(bars.index)
    ny = bars.index.tz_convert(NY) if bars.index.tz is not None else bars.index
    out: list[Level] = []
    far = bars.index[-1] + pd.Timedelta(days=3650)
    for P in periods:
        per = ny.tz_localize(None).to_period(P) if getattr(ny, "tz", None) is not None else ny.to_period(P)
        uniq = sorted(set(per))
        starts = {p: bars.index[per == p][0] for p in uniq}
        for k, p in enumerate(uniq):
            g = bars[per == p]
            nxt = uniq[k + 1] if k + 1 < len(uniq) else None
            if nxt is None:
                continue                                   # pågående period – inte färdig
            exp = starts[uniq[k + 1 + keep]] if k + 1 + keep < len(uniq) else far
            for side, price in (("high", g["high"].max()), ("low", g["low"].min())):
                out.append(Level(f"{PERIOD_NAMES[P]}{side[0]}", str(p), side, float(price),
                                 starts[nxt], exp))
    if events is not None and not events.empty:
        for kind, ts in zip(events["kind"], events["ts"]):
            hit = bars[(bars.index <= ts) & (bars.index + step > ts)]
            if hit.empty:
                continue
            b = hit.iloc[-1]
            for side in ("high", "low"):
                out.append(Level(f"{kind.lower()}_{side}", str(ts), side, float(b[side]),
                                 hit.index[-1] + step, hit.index[-1] + step * 20))
    return sorted(out, key=lambda l: l.active_from)


# ============================================================ FVG
def find_fvgs(h: np.ndarray, l: np.ndarray, start: int, end: int, kind: str) -> list[tuple[int, float, float]]:
    """FVG mellan stapel j-2 och j (j inom [start, end]). Returnerar (j, botten, topp)."""
    out = []
    for j in range(max(start, 2), end + 1):
        if kind == "bull" and l[j] > h[j - 2]:
            out.append((j, h[j - 2], l[j]))
        elif kind == "bear" and h[j] < l[j - 2]:
            out.append((j, h[j], l[j - 2]))
    return out


# ============================================================ motor
def run_engine(bars: pd.DataFrame, levels: list[Level], pair_bars: pd.DataFrame | None,
               pair_levels: list[Level] | None, p: dict) -> tuple[list[Trade], list[Setup]]:
    """Går igenom staplarna en i taget och returnerar (affärer, väntande setups)."""
    if pair_bars is not None and not pair_bars.empty:
        common = bars.index.intersection(pair_bars.index)
        bars, pair_bars = bars.loc[common], pair_bars.loc[common]
    n = len(bars)
    if n < 5:
        return [], []
    idx = bars.index
    o, h, l, c = (bars[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    ph = pair_bars["high"].to_numpy(float) if pair_bars is not None and not pair_bars.empty else None
    pl = pair_bars["low"].to_numpy(float) if pair_bars is not None and not pair_bars.empty else None
    pair_map = {lv.key: lv for lv in (pair_levels or [])}
    require_smt = p.get("require_smt", True)
    body_rule = p.get("body_rule", "close")        # "close" = stängningen avgör, "body" = hela kroppen
    fvg_lb, max_wait = int(p.get("fvg_lookback_bars", 30)), int(p.get("max_bars_to_trigger", 24))
    rr, buf = float(p.get("rr", 2.0)), float(p.get("stop_buffer_pct", 0.0005))
    max_hold, cost = int(p.get("max_hold_bars", 96)), float(p.get("cost_pct", 0.0002))

    level_starts = np.array([lv.active_from.value for lv in levels]) if levels else np.array([])
    pending: list[Setup] = []
    trades: list[Trade] = []
    active: list[Level] = []
    li = 0
    open_trade: Trade | None = None
    hold = 0

    for i in range(n):
        ts = idx[i]
        # aktivera nya nivåer, släpp utgångna
        while li < len(levels) and level_starts[li] <= ts.value:
            active.append(levels[li]); li += 1
        active = [lv for lv in active if not lv.consumed and lv.expires > ts]

        # --- hantera öppen affär (stopp först = försiktigt antagande)
        if open_trade is not None:
            t = open_trade
            hold += 1
            hit_stop = (l[i] <= t.stop) if t.direction > 0 else (h[i] >= t.stop)
            hit_tgt = (h[i] >= t.target) if t.direction > 0 else (l[i] <= t.target)
            if hit_stop or hit_tgt or hold >= max_hold:
                t.exit_ts = ts
                t.exit = t.stop if hit_stop else t.target if hit_tgt else c[i]
                t.exit_reason = "stopp" if hit_stop else "mål" if hit_tgt else "tid"
                risk = abs(t.entry - t.stop)
                t.r = round(((t.exit - t.entry) * t.direction - cost * t.entry * 2) / risk, 4)
                open_trade = None

        # --- trigga väntande setups (IFVG)
        still = []
        for s in pending:
            if i - s.sweep_i > max_wait:
                continue
            if (s.direction < 0 and h[i] > s.extreme) or (s.direction > 0 and l[i] < s.extreme):
                continue                                     # nytt extremvärde → ogiltig
            bot, top = s.fvg
            fire = (max(o[i], c[i]) < bot) if s.direction < 0 else (min(o[i], c[i]) > top)
            if fire and open_trade is None and i > s.sweep_i:
                entry = c[i]
                stop = s.extreme * (1 + buf) if s.direction < 0 else s.extreme * (1 - buf)
                risk = abs(entry - stop)
                if risk <= 0:
                    continue
                target = entry + s.direction * rr * risk
                open_trade = Trade(s.direction, ts, entry, stop, target, s.level.name, s.smt, s.fvg, s.sweep_ts)
                trades.append(open_trade)
                hold = 0
                continue
            still.append(s)
        pending = still

        # --- leta efter svep på denna stapel
        for lv in active:
            if lv.side == "high" and h[i] > lv.price:
                closed_beyond = (c[i] > lv.price) if body_rule == "close" else (max(o[i], c[i]) > lv.price)
                lv.consumed = True
                if closed_beyond:
                    continue                                 # kroppen stängde över → ogiltig
                direction, extreme = -1, h[i]
            elif lv.side == "low" and l[i] < lv.price:
                closed_beyond = (c[i] < lv.price) if body_rule == "close" else (min(o[i], c[i]) < lv.price)
                lv.consumed = True
                if closed_beyond:
                    continue
                direction, extreme = 1, l[i]
            else:
                continue

            # SMT-divergens mot korrelerad tillgång
            smt = "ej krav"
            if ph is not None:
                pv = pair_map.get(lv.key)
                if pv is None:
                    if require_smt:
                        continue
                else:
                    a = np.searchsorted(idx.values, pv.active_from.to_datetime64())
                    seg = slice(min(a, i), i + 1)
                    if lv.side == "high":
                        ok = np.max(ph[seg]) <= pv.price
                    else:
                        ok = np.min(pl[seg]) >= pv.price
                    if not ok:
                        continue
                    smt = f"paret nådde inte sin {lv.name} ({pv.price:.4g})"
            elif require_smt:
                continue

            # FVG som bildades i rörelsen MOT nivån
            kind = "bull" if direction < 0 else "bear"
            fv = find_fvgs(h, l, i - fvg_lb, i, kind)
            if not fv:
                continue
            j, bot, top = fv[-1]
            pending.append(Setup(direction, lv, i, ts, extreme, (bot, top), idx[j], smt))

    return trades, pending


# ============================================================ utvärdering
def trade_stats(trades: list[Trade], risk_pct: float = 0.01, split: pd.Timestamp | None = None) -> dict:
    closed = [t for t in trades if t.r is not None]

    def stats(ts: list[Trade]) -> dict:
        if not ts:
            return {"antal_affarer": 0}
        r = pd.Series([t.r for t in ts], index=pd.DatetimeIndex([t.exit_ts for t in ts]))
        eq = (1 + r * risk_pct).cumprod()
        dd = float((eq / eq.cummax() - 1).min())
        cum_r = r.cumsum()
        wins, losses = r[r > 0].sum(), -r[r < 0].sum()
        days = max((r.index[-1] - r.index[0]).days, 1)
        per_year = len(r) / days * 365.25
        return {
            "antal_affarer": len(r), "traffsakerhet": float((r > 0).mean()),
            "snitt_r": float(r.mean()), "total_r": float(r.sum()),
            "max_drawdown_r": float((cum_r - cum_r.cummax()).min()),
            "profit_factor": float(wins / losses) if losses > 0 else None,
            "max_drawdown": dd, "total_avkastning": float(eq.iloc[-1] - 1),
            "sharpe": float(r.mean() / r.std() * np.sqrt(per_year)) if len(r) > 2 and r.std() > 0 else 0.0,
            "ar": round(days / 365.25, 2),
        }

    out = stats(closed)
    if split is not None:
        out_is = stats([t for t in closed if t.entry_ts < split])
        out_oos = stats([t for t in closed if t.entry_ts >= split])
        return {"alla": out, "is": out_is, "oos": out_oos}
    return {"alla": out}
