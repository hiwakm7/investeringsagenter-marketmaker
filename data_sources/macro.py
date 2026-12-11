"""Makrokällor: FRED (USA), Riksbanken SWEA (Sverige), SCB PxWebApi 2 (Sverige)."""
from __future__ import annotations

import io
import re
from datetime import date

import numpy as np
import pandas as pd
import requests

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_API = "https://api.stlouisfed.org/fred/series/observations"
RIKSBANK_API = "https://api.riksbank.se/swea/v1"


def _clean(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s.replace(".", np.nan), errors="coerce").dropna()
    s.index = pd.to_datetime(s.index)
    return s[~s.index.duplicated()].sort_index()


# ---------------------------------------------------------------- FRED
def fetch_fred(session: requests.Session, series_id: str, start: str,
               api_key: str = "") -> pd.Series:
    """Hämtar en FRED-serie. Med API-nyckel används det officiella API:et, annars CSV-exporten."""
    if api_key:
        r = session.get(FRED_API, params={"series_id": series_id, "api_key": api_key,
                                          "file_type": "json", "observation_start": start},
                        timeout=30)
        r.raise_for_status()
        obs = r.json()["observations"]
        s = pd.Series({o["date"]: o["value"] for o in obs})
    else:
        r = session.get(FRED_CSV, params={"id": series_id, "cosd": start}, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        # Kolumnnamnet för datum har varierat (DATE / observation_date) – ta första kolumnen
        s = pd.Series(df.iloc[:, 1].values, index=df.iloc[:, 0].values)
    return _clean(s)


# ---------------------------------------------------------------- Riksbanken
def fetch_riksbank(session: requests.Session, series_id: str, start: str,
                   end: str | None = None, api_key: str = "") -> pd.Series:
    end = end or date.today().isoformat()
    headers = {"Ocp-Apim-Subscription-Key": api_key} if api_key else {}
    url = f"{RIKSBANK_API}/Observations/{series_id}/{start}/{end}"
    r = session.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    data = r.json()
    s = pd.Series({d["date"]: d["value"] for d in data})
    return _clean(s)


# ---------------------------------------------------------------- SCB
_PERIOD = re.compile(r"^(\d{4})(?:([MKQ])(\d{1,2}))?$")


def _scb_period(code: str) -> pd.Timestamp:
    m = _PERIOD.match(code.strip())
    if not m:
        return pd.Timestamp(code)
    year, kind, num = m.groups()
    if kind == "M":
        return pd.Timestamp(int(year), int(num), 1)
    if kind in ("K", "Q"):
        return pd.Timestamp(int(year), 3 * int(num) - 2, 1)
    return pd.Timestamp(int(year), 1, 1)


def fetch_scb(session: requests.Session, url: str) -> pd.Series:
    """Hämtar en tabell från SCB PxWebApi 2 (json-stat2). Alla dimensioner utom tid
    måste vara låsta till exakt ett värde i URL:en."""
    # SCB behöver outputFormat=json-stat2. Eurostat svarar redan i json-stat2 och tolkar
    # okända parametrar som dimensioner (HTTP 400), så där läggs den inte till.
    if "outputformat" not in url.lower() and "ec.europa.eu" not in url.lower():
        url += ("&" if "?" in url else "?") + "outputFormat=json-stat2"
    r = session.get(url, timeout=60)
    r.raise_for_status()
    return parse_jsonstat2(r.json())


def parse_jsonstat2(j: dict) -> pd.Series:
    dims, sizes, values = j["id"], j["size"], j["value"]
    time_dims = j.get("role", {}).get("time") or [d for d in dims if d.lower() in ("tid", "time")]
    if not time_dims:
        raise ValueError("Hittar ingen tidsdimension i json-stat2-svaret")
    tdim = time_dims[0]
    for d, n in zip(dims, sizes):
        if d != tdim and n != 1:
            raise ValueError(f"SCB-URL: dimensionen '{d}' har {n} värden – välj exakt ett")
    idx = j["dimension"][tdim]["category"]["index"]
    codes = sorted(idx, key=idx.get) if isinstance(idx, dict) else list(idx)
    if isinstance(values, dict):  # glest format
        values = [values.get(str(i)) for i in range(len(codes))]
    s = pd.Series(values, index=[_scb_period(c) for c in codes], dtype="float64")
    return s.dropna().sort_index()


# ---------------------------------------------------------------- hjälp
def rate_decisions(s: pd.Series, min_change: float = 0.01) -> pd.DataFrame:
    """Härleder räntebesked (datum + förändring) ur en styrränteserie."""
    s = s.dropna()
    diff = s.diff()
    ch = diff[diff.abs() >= min_change]
    return pd.DataFrame({"datum": ch.index, "ny_ranta": s.loc[ch.index].values,
                         "forandring_procentenheter": ch.values})
