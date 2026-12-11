"""Institutionella flöden (gratis källor):

* Mörkpool-proxy: FINRA:s dagliga fil över blankningsvolym i handel utanför börs (TRF/ADF).
  Hög andel "short volume" utanför börs brukar tolkas som att marknadsgaranter säljer till
  köpare, alltså ackumulation (samma idé som DIX-indikatorn). Det är en proxy och inte enskilda mörkpoolsaffärer.
* Insynshandel (Form 4) och institutionella innehav (13F) via yfinance (bara USA).
"""
from __future__ import annotations

import io

import pandas as pd
import requests

FINRA_CNMS = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d}.txt"

try:
    import yfinance as yf  # type: ignore
except ImportError:  # pragma: no cover
    yf = None


def finra_short_volume(session: requests.Session, day: pd.Timestamp) -> pd.DataFrame:
    """Kolumner: symbol, short_volume, total_volume, short_ratio. Tom DataFrame om filen saknas (helgdag)."""
    r = session.get(FINRA_CNMS.format(d=day.strftime("%Y%m%d")), timeout=60)
    if r.status_code in (403, 404):
        return pd.DataFrame()
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), sep="|")
    df = df[pd.to_numeric(df["TotalVolume"], errors="coerce") > 0]      # sista raden är en summering
    out = pd.DataFrame({"symbol": df["Symbol"].astype(str).str.replace(".", "-", regex=False),
                        "short_volume": pd.to_numeric(df["ShortVolume"]),
                        "total_volume": pd.to_numeric(df["TotalVolume"])})
    out["short_ratio"] = out["short_volume"] / out["total_volume"]
    return out


def insider_net(ticker: str, days: int = 90) -> dict | None:
    if yf is None:
        return None
    df = yf.Ticker(ticker).insider_transactions
    if df is None or df.empty:
        return {"kop": 0, "salj": 0, "netto_aktier": 0}
    date_col = next((c for c in ("Start Date", "Date") if c in df.columns), None)
    if date_col:
        df = df[pd.to_datetime(df[date_col]) >= pd.Timestamp.today() - pd.Timedelta(days=days)]
    text = df.get("Text", pd.Series([""] * len(df))).astype(str).str.lower()
    tx = df.get("Transaction", pd.Series([""] * len(df))).astype(str).str.lower()
    shares = pd.to_numeric(df.get("Shares", 0), errors="coerce").fillna(0)
    buy = text.str.contains("purchase") | tx.str.contains("buy|purchase")
    sell = text.str.contains("sale") | tx.str.contains("sell|sale")
    return {"kop": int(buy.sum()), "salj": int(sell.sum()),
            "netto_aktier": int(shares[buy].sum() - shares[sell].sum())}


def institutional_change(ticker: str) -> dict | None:
    """Summerar förändringen hos de största institutionella ägarna (senaste 13F)."""
    if yf is None:
        return None
    df = yf.Ticker(ticker).institutional_holders
    if df is None or df.empty or "pctChange" not in df.columns:
        return None
    ch = pd.to_numeric(df["pctChange"], errors="coerce").dropna()
    return {"agare": int(len(df)), "okar": int((ch > 0).sum()), "minskar": int((ch < 0).sum()),
            "median_forandring": float(ch.median()) if len(ch) else 0.0,
            "rapportdatum": str(df.get("Date Reported", pd.Series([None])).max())}
