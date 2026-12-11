"""STRATEGI 3 – Fundamental & institutionell aktiehandel.

Steg 1  Värdering: P/E, P/B, EV/EBITDA, P/S, FCF-avkastning, vinsttillväxt, skuldsättning jämfört
        med branschkollegor (samma GICS-sektor i universumet) och bolagets egen historik.
Steg 2  Smart money: ovanlig optionsaktivitet (riktning, volym/OI, IV-skevhet), mörkpool-proxy
        (FINRA), insynsköp och förändring hos institutionella ägare (13F).
Steg 3  Nyheter: värdefälla (strukturellt förfall) eller katalysator? Bolag utan nyhetsbevakning
        (alla utom Mag7) bedöms bara på de fundamentala värdefälle-kontrollerna.
Steg 4  Alla tre uppfyllda → position i optionsflödets riktning.

Flödesdata finns bara som ögonblicksbilder → strategin kan inte backtestas bakåt.
Den följs i stället framåt i facit-journalen.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from core.storage import Storage
from data_sources.insider import summarize as summarize_insider

TRAP_WORDS = {"fraud", "investigation", "bankruptcy", "chapter 11", "going concern", "delisting", "recall",
              "guidance cut", "cuts guidance", "lowers guidance", "restatement", "sec probe", "default",
              "bedrägeri", "konkurs", "utredning", "sänker prognos", "vinstvarning", "rekonstruktion"}
CATALYST_WORDS = {"launch", "approval", "approved", "fda", "acquisition", "acquire", "takeover", "buyout",
                  "buyback", "repurchase", "contract", "partnership", "raises guidance", "upgrade",
                  "lansering", "godkännande", "godkänd", "uppköp", "bud", "återköp", "order", "avtal",
                  "höjer prognos"}
CHEAP = {"pe_ttm": "P/E", "p_b": "P/B", "ev_ebitda": "EV/EBITDA", "p_s": "P/S"}


def _has(text: str, words: set[str]) -> list[str]:
    t = text.lower()
    return [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", t)]


class Strategi3Fundamental:
    name = "s3_fundamental"
    kind = "scanner"
    description = "Undervärderade bolag + institutionellt flöde + nyhetskatalysator"

    def __init__(self, params: dict):
        self.p = params

    # ------------------------------------------------------------ steg 1
    def valuation(self, store: Storage, universe) -> pd.DataFrame:
        rows = []
        for t in universe.stocks():
            f = {k: v["value"] for k, v in store.get_fundamentals(t).items()}
            if not f:
                continue
            if f.get("fritt_kassaflode") and f.get("borsvarde"):
                f["fcf_yield"] = f["fritt_kassaflode"] / f["borsvarde"]
            rows.append({"ticker": t, "sektor": universe.sector(t) or "okänd", **f})
        df = pd.DataFrame(rows)
        if df.empty:
            return df
        disc = float(self.p.get("discount_vs_sector", 0.2))
        scores, why = [], []
        for _, r in df.iterrows():
            peers = df[df["sektor"] == r["sektor"]]
            s, w = 0, []
            for col, label in CHEAP.items():
                if col in df and pd.notna(r.get(col)) and r[col] > 0:
                    med = peers[col][peers[col] > 0].median()
                    if pd.notna(med) and r[col] < med * (1 - disc):
                        s += 1; w.append(f"{label} {r[col]:.1f} mot sektorn {med:.1f}")
            if pd.notna(r.get("fcf_yield")) and r["fcf_yield"] > 0:
                med = peers["fcf_yield"].median() if "fcf_yield" in peers else np.nan
                if pd.isna(med) or r["fcf_yield"] > med:
                    s += 1; w.append(f"FCF-avkastning {r['fcf_yield']:.1%}")
            if pd.notna(r.get("vinsttillvaxt")) and r["vinsttillvaxt"] > 0:
                s += 1; w.append(f"vinsttillväxt {r['vinsttillvaxt']:.0%}")
            if pd.notna(r.get("skuld_eget_kapital")):
                med = peers["skuld_eget_kapital"].median()
                if pd.notna(med) and r["skuld_eget_kapital"] > 2 * med:
                    s -= 1; w.append("hög skuldsättning mot sektorn")
            hist = store.kv_get(f"pehist:{r['ticker']}")
            if hist and r.get("pe_ttm") and hist.get("snitt_pe_5ar"):
                if r["pe_ttm"] < 0.8 * hist["snitt_pe_5ar"]:
                    s += 1; w.append(f"P/E under eget 5-årssnitt ({hist['snitt_pe_5ar']:.1f})")
            scores.append(s); why.append(w)
        df["vardering_poang"], df["vardering_skal"] = scores, why
        df["undervarderad"] = (df["vardering_poang"] >= int(self.p.get("min_score", 3))) & (df.get("pe_ttm", 0) > 0)
        return df.sort_values("vardering_poang", ascending=False)

    # ------------------------------------------------------------ steg 2
    def smart_money(self, store: Storage, t: str) -> dict:
        flow = store.kv_get(f"flow:{t}") or {}
        direction = flow.get("riktning", "SAKNAS")
        confirm, notes = [], []
        dp = store.get_daily_metric(t, "dp_short_ratio")
        if len(dp) >= 20:
            z = (dp.iloc[-5:].mean() - dp.iloc[-60:].mean()) / (dp.iloc[-60:].std() or 1)
            dp_dir = "UPP" if z > 1 else "NED" if z < -1 else "NEUTRAL"
            notes.append(f"mörkpool-proxy z={z:+.1f} ({dp_dir})")
            confirm.append(dp_dir)
        rows = store.get_insider(t)
        if not rows.empty:
            ins = summarize_insider(rows, int(self.p.get("insider_lookback_days", 90)))
            if ins["kop"] or ins["salj"]:
                d = "UPP" if ins["netto_aktier"] > 0 else "NED" if ins["netto_aktier"] < 0 else "NEUTRAL"
                notes.append(f"insyn {ins['kop']} köp / {ins['salj']} sälj senaste 90 d ({d})")
                confirm.append(d)
        inst = store.kv_get(f"inst:{t}")
        if inst:
            d = "UPP" if inst.get("median_forandring", 0) > 0 else "NED" if inst.get("median_forandring", 0) < 0 else "NEUTRAL"
            notes.append(f"13F: {inst.get('okar', 0)} ökar, {inst.get('minskar', 0)} minskar ({d})")
            confirm.append(d)
        if flow:
            notes.insert(0, f"optioner: {flow.get('antal_ovanliga', 0)} ovanliga, nettoriktning "
                            f"{flow.get('nettoriktning', 0):+.2f}, IV-skev {flow.get('iv_skew_put_minus_call')}")
        ok = direction in ("UPP", "NED") and flow.get("antal_ovanliga", 0) >= 1 and \
            sum(c == direction for c in confirm) >= int(self.p.get("min_confirmations", 1))
        return {"uppfyllt": bool(ok), "riktning": direction, "noteringar": notes,
                "bekraftelser": sum(c == direction for c in confirm)}

    # ------------------------------------------------------------ steg 3
    def news_check(self, store: Storage, t: str, f: dict) -> dict:
        covered = self.p.get("news_tickers")          # None = alla bolag har nyhetsbevakning
        if covered is not None and t not in covered:
            # Ingen nyhetsbevakning (bara Mag7 bevakas): bedöm enbart de fundamentala värdefälle-kontrollerna,
            # katalysatorkravet gäller inte.
            traps = []
            if f.get("omsattningstillvaxt") is not None and f["omsattningstillvaxt"] < -0.05:
                traps.append("fallande omsättning")
            if f.get("vinstmarginal") is not None and f["vinstmarginal"] < 0:
                traps.append("negativ vinstmarginal")
            return {"uppfyllt": not traps, "vardefalla": traps, "katalysatorer": [], "sentiment": None,
                    "antal_nyheter": 0, "nyhetsbevakning": False, "notering": "ingen nyhetsbevakning"}
        n = store.get_news(t, limit=40)
        titles = " | ".join(n["title"].tolist()) if not n.empty else ""
        traps = _has(titles, TRAP_WORDS)
        cats = _has(titles, CATALYST_WORDS)
        if f.get("omsattningstillvaxt") is not None and f["omsattningstillvaxt"] < -0.05:
            traps.append("fallande omsättning")
        if f.get("vinstmarginal") is not None and f["vinstmarginal"] < 0:
            traps.append("negativ vinstmarginal")
        sent = float(n["sentiment"].mean()) if not n.empty else 0.0
        ok = not traps and sent >= -0.1 and (bool(cats) or not self.p.get("require_catalyst", True))
        return {"uppfyllt": ok, "vardefalla": traps, "katalysatorer": cats,
                "sentiment": round(sent, 2), "antal_nyheter": int(len(n)), "nyhetsbevakning": True}

    # ------------------------------------------------------------ allt
    def scan(self, store: Storage, universe) -> dict:
        val = self.valuation(store, universe)
        if val.empty:
            return {"kandidater": [], "signaler": [], "screenade": 0}
        cands = val[val["undervarderad"]].head(int(self.p.get("max_candidates", 40)))
        sig = []
        for _, r in cands.iterrows():
            t = r["ticker"]
            f = {k: (None if pd.isna(v) else v) for k, v in r.items() if not isinstance(v, list)}
            sm = self.smart_money(store, t)
            nw = self.news_check(store, t, f)
            all_ok = sm["uppfyllt"] and nw["uppfyllt"]
            action = ("KÖP" if sm["riktning"] == "UPP" else "SÄLJ") if all_ok else "BEHÅLL"
            sig.append({"ticker": t, "action": action, "status": "NY SIGNAL" if all_ok else "BEVAKA",
                        "riktning": "LÅNG" if action == "KÖP" else "KORT" if action == "SÄLJ" else None,
                        "steg1_vardering": {"poang": int(r["vardering_poang"]), "skal": r["vardering_skal"],
                                            "sektor": r["sektor"]},
                        "steg2_smart_money": sm, "steg3_nyheter": nw})
        return {"screenade": int(len(val)), "kandidater": cands["ticker"].tolist(), "signaler": sig}
