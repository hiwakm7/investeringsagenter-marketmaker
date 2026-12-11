"""Insynshandel – USA och Sverige.

USA:     SEC EDGAR (officiellt, gratis). Löpande flöde av Form 4-anmälningar → XML per anmälan.
         Bara öppna marknadsaffärer räknas som köp/sälj (transaktionskod P = köp, S = sälj).
Sverige: Finansinspektionens insynsregister (marknadssok.fi.se), sökning per publiceringsdag.
         Karaktär "Förvärv" = köp, "Avyttring" = sälj (tilldelningar, teckning m.m. räknas inte).
"""
from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import xml.etree.ElementTree as ET

import pandas as pd
import requests

SEC_CURRENT = "https://www.sec.gov/cgi-bin/browse-edgar"
SEC_INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"
SEC_DOC = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
FI_SEARCH = "https://marknadssok.fi.se/Publiceringsklient/sv-SE/Search/Search"
ATOM = "{http://www.w3.org/2005/Atom}"


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


# =================================================================== USA – SEC Form 4
def sec_recent_form4(session: requests.Session, pages: int = 4) -> list[dict]:
    """Senaste Form 4-anmälningarna (alla bolag). Returnerar [{cik, acc, filed}] för emittenterna."""
    out, seen = [], set()
    for p in range(pages):
        r = session.get(SEC_CURRENT, params={"action": "getcurrent", "type": "4", "owner": "include",
                                             "count": 100, "start": p * 100, "output": "atom"}, timeout=30)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for e in root.iter(f"{ATOM}entry"):
            title = e.findtext(f"{ATOM}title") or ""
            if "(Issuer)" not in title:
                continue
            m = re.search(r"\((\d{10})\)", title)
            link = e.find(f"{ATOM}link")
            href = link.get("href") if link is not None else ""
            acc = re.search(r"/(\d{10}-\d{2}-\d{6})-index", href) or re.search(r"(\d{18})", href)
            if m and acc:
                key = (int(m.group(1)), acc.group(1).replace("-", ""))
                if key not in seen:
                    seen.add(key)
                    out.append({"cik": key[0], "acc": key[1], "filed": e.findtext(f"{ATOM}updated")})
    return out


SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"


def sec_company_form4(session: requests.Session, cik: int, since: str) -> list[dict]:
    """Historiska Form 4-anmälningar för ett bolag (för bakåtfyllning). Returnerar [{cik, acc, filed}]."""
    r = session.get(SEC_SUBMISSIONS.format(cik=cik), timeout=30)
    r.raise_for_status()
    rec = r.json().get("filings", {}).get("recent", {})
    out = []
    for form, acc, filed in zip(rec.get("form", []), rec.get("accessionNumber", []), rec.get("filingDate", [])):
        if form == "4" and filed >= since:
            out.append({"cik": cik, "acc": acc.replace("-", ""), "filed": filed})
    return out


def sec_parse_form4(session: requests.Session, cik: int, acc: str) -> list[dict]:
    r = session.get(SEC_INDEX.format(cik=cik, acc=acc), timeout=30)
    r.raise_for_status()
    items = r.json().get("directory", {}).get("item", [])
    xml_name = next((i["name"] for i in items if i["name"].endswith(".xml")
                     and not i["name"].startswith("xsl")), None)
    if not xml_name:
        return []
    x = session.get(SEC_DOC.format(cik=cik, acc=acc, doc=xml_name), timeout=30)
    x.raise_for_status()
    root = ET.fromstring(x.content)
    owner = root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or ""
    rel = root.find(".//reportingOwner/reportingOwnerRelationship")
    role = ""
    if rel is not None:
        role = rel.findtext("officerTitle") or ("Styrelseledamot" if rel.findtext("isDirector") in ("1", "true") else
                                                 "10 %-ägare" if rel.findtext("isTenPercentOwner") in ("1", "true") else "")
    symbol = (root.findtext(".//issuer/issuerTradingSymbol") or "").upper().replace(".", "-")
    rows = []
    for tx in root.iter("nonDerivativeTransaction"):
        code = tx.findtext("transactionCoding/transactionCode") or ""
        if code not in ("P", "S"):
            continue
        shares = float(tx.findtext("transactionAmounts/transactionShares/value") or 0)
        price = float(tx.findtext("transactionAmounts/transactionPricePerShare/value") or 0)
        date = tx.findtext("transactionDate/value") or ""
        rows.append({"id": _id("SEC", acc, date, shares, price, code), "ticker": symbol, "land": "USA",
                     "datum": date[:10], "person": owner, "roll": role,
                     "typ": "KÖP" if code == "P" else "SÄLJ", "antal": shares, "pris": price,
                     "varde": shares * price, "valuta": "USD", "kalla": "SEC Form 4"})
    return rows


# =================================================================== Sverige – Finansinspektionen
FI_COLS = {"Publiceringsdatum": "publicerad", "Emittent": "emittent", "Person i ledande ställning": "person",
           "Befattning": "roll", "Karaktär": "karaktar", "Instrumenttyp": "instrumenttyp", "ISIN": "isin",
           "Transaktionsdatum": "datum", "Volym": "antal", "Pris": "pris", "Valuta": "valuta", "Status": "status"}


def _num(x) -> float:
    s = str(x).replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def fi_transactions(session: requests.Session, day: pd.Timestamp, max_pages: int = 20) -> pd.DataFrame:
    """Alla insynsaffärer publicerade en viss dag (alla sidor)."""
    frames = []
    d = day.strftime("%Y-%m-%d")
    for page in range(1, max_pages + 1):
        r = session.get(FI_SEARCH, params={"SearchFunctionType": "Insyn", "Publiceringsdatum.From": d,
                                           "Publiceringsdatum.To": d, "button": "search", "Page": page}, timeout=30)
        r.raise_for_status()
        try:
            tables = pd.read_html(io.StringIO(r.text), thousands=None, decimal=",")
        except ValueError:
            break
        t = next((t for t in tables if "Emittent" in t.columns), None)
        if t is None or t.empty:
            break
        if frames and t.iloc[0].equals(frames[-1].iloc[0]):
            break                  # sidan upprepas = vi har nått slutet
        frames.append(t)
        if page == 1:
            page_size = len(t)
        elif len(t) < page_size:   # sista (ofullständiga) sidan
            break
        if len(t) < 10:
            break
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True).rename(columns=FI_COLS)
    return df[[c for c in FI_COLS.values() if c in df.columns]]


def _norm(name: str) -> str:
    n = unicodedata.normalize("NFKD", str(name).lower())
    n = re.sub(r"\(publ\)|aktiebolag|\bab\b|\bser\b|\bserie\b|\bclass\b|\bltd\b|\bplc\b|\binc\b|\boyj\b", " ", n)
    n = re.sub(r"\b[ab]\b", " ", n)               # aktieslag A/B
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def match_fi_issuer(issuer: str, universe_names: dict[str, str], overrides: dict[str, str]) -> str | None:
    """Matchar FI:s emittentnamn mot svenska aktier i universumet (namn från indexlistan)."""
    if issuer in overrides:
        return overrides[issuer]
    ni = _norm(issuer)
    if not ni:
        return None
    for ticker, name in universe_names.items():
        nn = _norm(name)
        if nn and (nn == ni or nn.split()[0] == ni.split()[0] and len(nn.split()[0]) >= 4):
            return ticker
    return None


def fi_to_rows(df: pd.DataFrame, universe_names: dict[str, str], overrides: dict[str, str]) -> list[dict]:
    rows = []
    for _, r in df.iterrows():
        kar = str(r.get("karaktar", ""))
        typ = "KÖP" if kar.startswith("Förvärv") else "SÄLJ" if kar.startswith("Avyttring") else None
        if typ is None or str(r.get("status", "")).lower().startswith("makuler"):
            continue
        t = match_fi_issuer(str(r.get("emittent", "")), universe_names, overrides)
        if not t:
            continue
        antal, pris = _num(r.get("antal")), _num(r.get("pris"))
        rows.append({"id": _id("FI", r.get("publicerad"), r.get("person"), r.get("datum"), antal, pris, typ),
                     "ticker": t, "land": "Sverige", "datum": str(r.get("datum"))[:10], "person": str(r.get("person")),
                     "roll": str(r.get("roll")), "typ": typ, "antal": antal, "pris": pris, "varde": antal * pris,
                     "valuta": str(r.get("valuta") or "SEK"), "kalla": "Finansinspektionen"})
    return rows


def summarize(rows: pd.DataFrame, days: int = 90) -> dict:
    if rows.empty:
        return {"kop": 0, "salj": 0, "netto_aktier": 0, "netto_varde": 0}
    r = rows[pd.to_datetime(rows["datum"], errors="coerce") >= pd.Timestamp.today() - pd.Timedelta(days=days)]
    buy, sell = r[r["typ"] == "KÖP"], r[r["typ"] == "SÄLJ"]
    return {"kop": int(len(buy)), "salj": int(len(sell)),
            "netto_aktier": float(buy["antal"].sum() - sell["antal"].sum()),
            "netto_varde": float(buy["varde"].sum() - sell["varde"].sum()),
            "senaste": r.sort_values("datum").tail(5)[["datum", "person", "roll", "typ", "antal", "pris", "valuta"]]
            .to_dict("records")}
