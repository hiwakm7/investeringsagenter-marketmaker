"""Händelsekalender: KPI (CPI), sysselsättningsrapport (NFP), FOMC-räntebesked och optionsutgångar (OPEX).

* Med FRED API-nyckel hämtas exakta publiceringsdatum (även kommande) från FRED:
  release_id 10 = Consumer Price Index, 50 = Employment Situation, 101 = FOMC Press Release.
* Utan nyckel: FOMC-datum från config, NFP ≈ första fredagen i månaden, KPI saknas (varning).
* OPEX beräknas: månatlig = tredje fredagen, kvartalsvis = tredje fredagen i mars/juni/sept/dec.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import requests

FRED_RELEASE_DATES = "https://api.stlouisfed.org/fred/release/dates"
NY = "America/New_York"


def fred_release_dates(session: requests.Session, release_id: int, api_key: str,
                       start: str = "2015-01-01") -> list[date]:
    r = session.get(FRED_RELEASE_DATES, params={
        "release_id": release_id, "api_key": api_key, "file_type": "json",
        "realtime_start": start, "include_release_dates_with_no_data": "true",
        "sort_order": "asc", "limit": 10000}, timeout=30)
    r.raise_for_status()
    return sorted({pd.Timestamp(d["date"]).date() for d in r.json()["release_dates"]
                   if d["date"] >= start})


def at_ny_time(days: list[date], hhmm: str) -> list[pd.Timestamp]:
    h, m = map(int, hhmm.split(":"))
    return [pd.Timestamp(d.year, d.month, d.day, h, m, tz=NY) for d in days]


def first_fridays(start: str, months_ahead: int = 3) -> list[date]:
    out, d = [], pd.Timestamp(start).replace(day=1)
    end = pd.Timestamp.today() + pd.DateOffset(months=months_ahead)
    while d <= end:
        f = d + pd.Timedelta(days=(4 - d.weekday()) % 7)
        out.append(f.date())
        d += pd.DateOffset(months=1)
    return out


def third_friday(y: int, m: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d + timedelta(days=14)


def opex_dates(start: str = "2005-01-01", months_ahead: int = 6) -> pd.DataFrame:
    """Alla månatliga optionsutgångar; kolumnen 'kvartal' = True för mars/juni/sept/dec (triple witching)."""
    rows, d = [], pd.Timestamp(start).replace(day=1)
    end = pd.Timestamp.today() + pd.DateOffset(months=months_ahead)
    while d <= end:
        rows.append({"datum": pd.Timestamp(third_friday(d.year, d.month)), "kvartal": d.month in (3, 6, 9, 12)})
        d += pd.DateOffset(months=1)
    return pd.DataFrame(rows)


def days_to_opex(ts: pd.Timestamp, opex: pd.DataFrame) -> tuple[int, bool]:
    """Antal handelsdagar (ungefär) till närmaste OPEX (negativt = efter) och om det är kvartalsvis."""
    d = pd.Timestamp(ts).tz_localize(None).normalize() if pd.Timestamp(ts).tzinfo else pd.Timestamp(ts).normalize()
    diff = (opex["datum"] - d).dt.days
    i = diff.abs().idxmin()
    return int(diff.loc[i]), bool(opex.loc[i, "kvartal"])
