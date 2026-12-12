"""Nyheter via RSS (Google News + Yahoo Finance) samt en enkel ordlistebaserad sentimentpoäng."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}"
YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"

POS = {"beat", "beats", "record", "growth", "upgrade", "upgraded", "surge", "rally", "strong",
       "profit", "raises", "buy", "outperform", "rekord", "ökar", "höjer", "stark", "vinst",
       "tillväxt", "uppgradera", "köp", "lyfter", "rusar", "överträffar"}
NEG = {"miss", "misses", "downgrade", "downgraded", "loss", "falls", "plunge", "weak", "cut",
       "cuts", "lawsuit", "probe", "warning", "layoffs", "sell", "underperform", "förlust",
       "sänker", "svag", "varsel", "rasar", "faller", "nedgradera", "sälj", "varning",
       "utredning", "stämning", "missar"}


def sentiment(text: str) -> float:
    """-1 … +1. OBS: mycket enkel metod – byt gärna mot en språkmodell senare."""
    words = re.findall(r"[a-zåäöA-ZÅÄÖ]+", text.lower())
    p = sum(w in POS for w in words)
    n = sum(w in NEG for w in words)
    return 0.0 if p + n == 0 else (p - n) / (p + n)


def parse_rss(xml_text: str | bytes, ticker: str | None, source: str) -> list[dict]:
    # Ta bort ev. BOM/blanksteg före "<?xml" (t.ex. federalreserve.gov) – annars ParseError
    if isinstance(xml_text, bytes):
        xml_text = xml_text.decode("utf-8-sig", errors="replace")
    root = ET.fromstring(xml_text.lstrip("\ufeff \r\n\t"))
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate")
        try:
            published = parsedate_to_datetime(pub).isoformat() if pub else None
        except (TypeError, ValueError):
            published = None
        if not title:
            continue
        out.append({"id": hashlib.sha1((link or title).encode()).hexdigest(),
                    "ticker": ticker, "published": published, "title": title,
                    "link": link, "source": source, "sentiment": sentiment(title)})
    return out


def fetch_ticker_news(session: requests.Session, ticker: str, name: str,
                      limit: int = 15, yahoo_guard=None,
                      yahoo_session: requests.Session | None = None) -> list[dict]:
    """Google News + Yahoo Finance RSS. Med yahoo_guard hoppas Yahoo över när det är spärrat (429)."""
    items: list[dict] = []
    swedish = ticker.endswith(".ST")
    hl, gl, lang = ("sv", "SE", "sv") if swedish else ("en-US", "US", "en")
    q = quote_plus(f'"{name}" aktie' if swedish else f'"{name}" stock')
    r = session.get(GOOGLE_NEWS.format(q=q, hl=hl, gl=gl, lang=lang), timeout=30)
    if r.ok:
        items += parse_rss(r.text, ticker, "Google News")[:limit]
    if yahoo_guard is not None and yahoo_guard.is_blocked():
        return items
    r = (yahoo_session or session).get(YAHOO_RSS.format(ticker=ticker), timeout=30)
    if r.status_code == 429 and yahoo_guard is not None:
        yahoo_guard.record_429()
    elif r.ok and r.text.lstrip().startswith("<"):
        items += parse_rss(r.text, ticker, "Yahoo Finance")[:limit]
        if yahoo_guard is not None:
            yahoo_guard.record_success()
    return items


GEO_QUERIES = [
    "sanctions OR tariffs OR \"trade war\" markets",
    "military strike OR invasion OR missile attack markets",
    "OPEC OR \"oil supply\" disruption",
    "central bank emergency OR rate decision surprise",
]
GEO_HIGH = {"invasion", "war", "missile", "attack", "sanctions", "tariff", "tariffs", "embargo",
            "blockade", "nuclear", "default", "emergency", "krig", "sanktioner", "tullar", "anfall"}


def geo_severity(title: str) -> float:
    words = set(re.findall(r"[a-zåäö]+", title.lower()))
    return min(1.0, len(words & GEO_HIGH) / 2)


def fetch_geopolitics(session: requests.Session, limit: int = 20) -> list[dict]:
    """Rubriker om geopolitik; 'sentiment'-fältet används här som allvarlighetsgrad 0–1."""
    items: list[dict] = []
    for q in GEO_QUERIES:
        r = session.get(GOOGLE_NEWS.format(q=quote_plus(q), hl="en-US", gl="US", lang="en"), timeout=30)
        if r.ok:
            for it in parse_rss(r.text, "GEO", "Google News geopolitik")[:limit]:
                it["sentiment"] = geo_severity(it["title"])
                items.append(it)
    return items


def fetch_feed(session: requests.Session, url: str, label: str | None = None) -> list[dict]:
    r = session.get(url, timeout=30)
    r.raise_for_status()
    return parse_rss(r.content, None, label or url)
