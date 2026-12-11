"""Klassning av nyhetsrubriker efter marknadspåverkan: HIGH, MID eller LOW.

Reglerna är medvetet enkla och genomskinliga (nyckelord + källans tyngd), så att det alltid går att
se VARFÖR en rubrik fick sin klass. Bara HIGH och MID sparas (se [news] min_impact i config).

  HIGH  resultat/prognos, Fed/räntebesked, KPI/inflation, jobbrapport, förvärv/fusion, myndigheter
        och handelsåtgärder, stora domar/förlikningar, byte av VD/CFO, stora driftavbrott/återkallelser,
        aktiesplit, stora återköp, eskalerande geopolitik
  MID   analytikers betyg/riktkurs, större produktlanseringar, partnerskap/kontrakt, investeringar,
        varsel, ledningens uttalanden, leverantörskedja
  LOW   listor och åsikter, rena kursrörelser utan orsak, källor med låg tyngd

Endast tunga källor (Reuters, Bloomberg, WSJ, FT, CNBC, AP, Barron's, MarketWatch, federalreserve.gov)
kan ge HIGH. Övriga källor får högst MID.
"""
from __future__ import annotations

import difflib
import re

IMPACT_RANK = {"low": 0, "mid": 1, "high": 2}

# (kategori, nyckelord). Ordningen spelar roll: första träffen ger kategorin.
HIGH_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Centralbank/ränta", ("fed", "fomc", "federal reserve", "powell", "rate decision", "rate cut", "rate hike",
                           "raises rates", "cuts rates", "interest rate", "interest rates", "monetary policy",
                           "riksbank", "ecb", "styrränta", "räntebesked")),
    ("Inflation", ("cpi", "inflation", "consumer price", "consumer prices", "pce", "kpi", "kpif")),
    ("Jobbrapport", ("nonfarm", "non-farm", "payrolls", "jobs report", "unemployment rate", "jobless claims",
                     "nfp", "arbetslöshet")),
    ("Rapport/prognos", ("earnings", "results", "revenue", "guidance", "forecast", "forecasts", "beats", "beat",
                         "misses", "miss", "outlook", "quarterly profit", "eps", "kvartalsrapport", "delårsrapport",
                         "rapport", "prognos")),
    ("Förvärv/fusion", ("acquire", "acquires", "acquisition", "merger", "merge", "takeover", "buyout",
                        "deal to buy", "agrees to buy", "offer to buy", "bid for", "förvärv", "uppköp", "fusion", "bud på")),
    ("Myndighet/reglering", ("doj", "justice department", "ftc", "sec charges", "sec probe", "sec investigation",
                             "antitrust", "eu fine", "eu fines", "fined", "fine", "fines", "european commission", "ban", "bans", "banned",
                             "export controls", "export control", "export curbs", "tariff", "tariffs", "sanctions",
                             "regulator", "regulators", "probe", "konkurrensverket", "böter", "tullar")),
    ("Rättsfall", ("verdict", "ruling", "court rules", "judge rules", "settlement", "settles", "lawsuit",
                   "jury", "dom", "förlikning")),
    ("Ledningsbyte", ("ceo steps down", "ceo to step down", "names new ceo", "appoints ceo", "new ceo",
                      "cfo steps down", "new cfo", "names cfo", "resigns", "ousted", "succession",
                      "ny vd", "vd avgår", "ny cfo")),
    ("Driftstörning/återkallelse", ("outage", "outages", "recall", "recalls", "data breach", "cyberattack",
                                    "hack", "grounded", "driftstörning", "återkallar")),
    ("Aktiesplit/återköp", ("stock split", "share split", "buyback", "share repurchase", "repurchase program",
                            "återköp", "aktiesplit")),
    ("Geopolitik", ("war", "invasion", "invades", "missile", "missiles", "airstrike", "airstrikes", "military strike",
                    "attack", "nuclear", "embargo", "blockade", "escalation", "escalates", "ceasefire collapses",
                    "krig", "invasion", "anfall", "sanktioner")),
]
MID_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Analytiker", ("upgrade", "upgrades", "upgraded", "downgrade", "downgrades", "downgraded", "price target",
                    "target price", "initiates coverage", "initiated", "overweight", "underweight", "outperform",
                    "underperform", "buy rating", "sell rating", "riktkurs", "höjer till köp", "sänker till sälj")),
    ("Produkt", ("launch", "launches", "launched", "unveils", "unveiled", "introduces", "announces new",
                 "release", "releases", "rollout", "rolls out", "lanserar", "lansering")),
    ("Partnerskap/kontrakt", ("partnership", "partners with", "teams up", "contract", "deal", "agreement",
                              "signs", "wins", "awarded", "samarbete", "avtal", "order")),
    ("Investering", ("invest", "invests", "investment", "capex", "capital expenditure", "data center",
                     "data centers", "factory", "plant", "spending", "investerar", "investering")),
    ("Varsel", ("layoffs", "layoff", "job cuts", "cuts jobs", "cut jobs", "restructuring", "varsel", "varslar")),
    ("Ledningens uttalande", ("ceo says", "cfo says", "chief executive says", "executive says", "says ceo",
                              "interview", "conference", "keynote", "shareholder letter", "vd säger")),
    ("Leverantörskedja", ("supply chain", "supplier", "suppliers", "shortage", "shortages", "chip supply",
                          "production", "orders from", "leverantör")),
]

# Listor och åsikter → LOW
LOW_PATTERNS = (
    r"stocks? to buy", r"should you buy", r"\bprediction", r"here'?s why", r"\btop \d+\b", r"\btop (five|ten)\b",
    r"\bbest\b", r"millionaire", r" vs\.? ", r"\bcould\b", r"\bbuy now\b", r"\bis it time to\b",
    r"\bwhat (investors|you) need to know\b", r"\bmy favorite\b", r"\bno-brainer\b", r"\bforever\b",
    r"\bbillionaire\b", r"\bdown \d+% .* buy\b", r"\bdon'?t miss\b",
)
# Källor med låg tyngd → LOW
LOW_SOURCES = ("motley fool", "fool.com", "the motley fool", "zacks", "investorplace", "24/7 wall st",
               "247wallst", "seeking alpha", "seekingalpha")
# Källor som kan ge HIGH
TOP_SOURCES = ("reuters", "bloomberg", "wall street journal", "wsj", "financial times", "ft.com", "cnbc",
               "associated press", "ap news", "apnews", "barron's", "barrons", "marketwatch",
               "federalreserve.gov", "federal reserve", "demo")
# Benzinga: listor räknas som LOW, övrigt högst MID
LIST_HINT = re.compile(r"\b(\d+|five|ten|three) (stocks|things|reasons|charts|picks)\b", re.I)
# Kursrörelse utan orsak, t.ex. "Apple stock falls 2%"
MOVE_ONLY = re.compile(r"\b(stock|shares?)\b.*\b(rise|rises|rose|fall|falls|fell|jump|jumps|drop|drops|slide|slides|"
                       r"climb|climbs|gain|gains|sink|sinks|surge|surges|tumble|tumbles|soar|soars)\b", re.I)
# "Stor" dom/förlikning/återköp: ett belopp i miljarder eller hundratals miljoner
BIG_AMOUNT = re.compile(r"\$\s?\d+(\.\d+)?\s?(billion|bn|b\b)|\b\d+(\.\d+)?\s?(billion|miljarder)\b|"
                        r"\$\s?\d{3}\s?(million|m\b)", re.I)


def publisher(title: str, source: str | None) -> str:
    """Google News lägger utgivaren sist i rubriken: 'Rubrik - Reuters'."""
    src = (source or "").strip()
    m = re.search(r"\s[-–|]\s([^-–|]{2,40})$", title or "")
    if m and (not src or src.lower() in ("google news", "yahoo finance", "makro", "google news geopolitik")):
        return m.group(1).strip()
    return src


def _clean_title(title: str) -> str:
    return re.sub(r"\s[-–|]\s[^-–|]{2,40}$", "", title or "").strip()


def _match(text: str, words: tuple[str, ...]) -> list[str]:
    return [w for w in words if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", text)]


def classify(title: str, source: str | None = None, ticker: str | None = None) -> dict:
    """Returnerar {"impact": "high"|"mid"|"low", "kategori": str, "skal": str}."""
    pub = publisher(title, source)
    text = _clean_title(title).lower()
    src = pub.lower()

    if any(s in src for s in LOW_SOURCES):
        return {"impact": "low", "kategori": "Låg tyngd", "skal": f"källa med låg tyngd ({pub})"}
    for p in LOW_PATTERNS:
        if re.search(p, text):
            return {"impact": "low", "kategori": "Lista/åsikt", "skal": "lista eller åsiktstext"}
    if "benzinga" in src and LIST_HINT.search(text):
        return {"impact": "low", "kategori": "Lista/åsikt", "skal": "Benzinga-lista"}

    top = any(s in src for s in TOP_SOURCES)
    for kat, words in HIGH_RULES:
        hit = _match(text, words)
        if not hit:
            continue
        # Dom/förlikning och återköp räknas bara som HIGH om de är stora
        if kat in ("Rättsfall", "Aktiesplit/återköp") and not (BIG_AMOUNT.search(text) or "split" in text):
            if kat == "Rättsfall" and not any(w in text for w in ("verdict", "ruling", "court rules", "judge rules")):
                return {"impact": "mid", "kategori": kat, "skal": f"rättsfall utan stort belopp ({hit[0]})"}
            if kat == "Aktiesplit/återköp":
                return {"impact": "mid", "kategori": kat, "skal": f"återköp utan stort belopp ({hit[0]})"}
        if top:
            return {"impact": "high", "kategori": kat, "skal": f"{kat.lower()} ({hit[0]}) från {pub}"}
        return {"impact": "mid", "kategori": kat,
                "skal": f"{kat.lower()} ({hit[0]}), men källan ({pub or 'okänd'}) kan inte ge HIGH"}
    for kat, words in MID_RULES:
        hit = _match(text, words)
        if hit:
            return {"impact": "mid", "kategori": kat, "skal": f"{kat.lower()} ({hit[0]})"}
    if MOVE_ONLY.search(text):
        return {"impact": "low", "kategori": "Kursrörelse", "skal": "kursrörelse utan angiven orsak"}
    return {"impact": "low", "kategori": "Övrigt", "skal": "inga nyckelord för marknadspåverkan"}


def meets(impact: str | None, min_impact: str = "mid") -> bool:
    return IMPACT_RANK.get((impact or "low").lower(), 0) >= IMPACT_RANK.get(min_impact.lower(), 1)


def is_duplicate(title: str, previous: list[str], threshold: float = 0.8) -> bool:
    """Liknar rubriken (difflib-kvot > threshold) någon av de tidigare rubrikerna?"""
    t = _clean_title(title).lower()
    return any(difflib.SequenceMatcher(None, t, _clean_title(p).lower()).ratio() > threshold for p in previous)
