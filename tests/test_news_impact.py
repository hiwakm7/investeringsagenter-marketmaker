"""Tester för nyhetsklassningen (HIGH/MID/LOW), lagringen och strategi 3 utan nyhetsbevakning."""
import sqlite3

import pandas as pd
import pytest

from agents import AGENTS
from core.base_agent import Context
from core.bus import MessageBus
from core.config import load_config
from core.storage import Storage
from data_sources.news_impact import classify, is_duplicate, meets, publisher


@pytest.fixture()
def ctx(tmp_path):
    cfg = load_config(demo=True)
    cfg["general"]["db_path"] = str(tmp_path / "db" / "agents.db")
    cfg["general"]["reports_dir"] = str(tmp_path / "reports")
    store = Storage(cfg["general"]["db_path"])
    return Context(cfg, store, MessageBus(store))


# Verkliga rubriker i Google News-format ("Rubrik - Utgivare")
CASES = [
    # HIGH från tunga källor
    ("Apple's quarterly revenue beats estimates on strong iPhone sales - Reuters", "AAPL", "high", "Rapport/prognos"),
    ("Nvidia forecasts third-quarter revenue above estimates - Reuters", "NVDA", "high", "Rapport/prognos"),
    ("Fed holds rates steady, signals two cuts this year - CNBC", "MARKNAD", "high", "Centralbank/ränta"),
    ("US consumer prices rise more than expected in January - Reuters", "ES=F", "high", "Inflation"),
    ("US job growth beats expectations; unemployment rate falls to 4.0% - Reuters", "NQ=F", "high", "Jobbrapport"),
    ("Microsoft to acquire Activision Blizzard for $68.7 billion - Bloomberg", "MSFT", "high", "Förvärv/fusion"),
    ("Google loses landmark antitrust case as judge rules search monopoly illegal - The Wall Street Journal",
     "GOOGL", "high", "Myndighet/reglering"),
    ("US tightens export controls on Nvidia AI chips to China - Financial Times", "NVDA", "high", "Myndighet/reglering"),
    ("EU fines Meta 798 million euros over Facebook Marketplace - Reuters", "META", "high", "Myndighet/reglering"),
    ("Tesla recalls over 2 million vehicles to fix Autopilot - AP News", "TSLA", "high", "Driftstörning/återkallelse"),
    ("Apple announces record $110 billion buyback - CNBC", "AAPL", "high", "Aktiesplit/återköp"),
    ("Nvidia announces 10-for-1 stock split - MarketWatch", "NVDA", "high", "Aktiesplit/återköp"),
    # Samma typ av nyhet från en källa som inte kan ge HIGH → MID
    ("Amazon beats earnings estimates as AWS grows - Yahoo Finance", "AMZN", "mid", "Rapport/prognos"),
    # MID
    ("Morgan Stanley raises Apple price target to $273 - Investing.com", "AAPL", "mid", "Analytiker"),
    ("Microsoft and OpenAI sign new partnership agreement - Reuters", "MSFT", "mid", "Partnerskap/kontrakt"),
    ("Meta unveils Orion augmented reality glasses - The Verge", "META", "mid", "Produkt"),
    ("Amazon to cut 14,000 corporate jobs in layoffs - Reuters", "AMZN", "mid", "Varsel"),
    # LOW: listor, åsikter, källor med låg tyngd, kursrörelser utan orsak
    ("3 Magnificent Seven Stocks to Buy Right Now - The Motley Fool", "AAPL", "low", None),
    ("Should You Buy Nvidia Stock Before Earnings? - Yahoo Finance", "NVDA", "low", None),
    ("Prediction: This Will Be Tesla's Next Big Move - The Motley Fool", "TSLA", "low", None),
    ("Here's Why Amazon Stock Is a Buy - InvestorPlace", "AMZN", "low", None),
    ("Nvidia vs. AMD: Which AI Stock Is the Better Buy? - Zacks", "NVDA", "low", None),
    ("Could Meta Become a $3 Trillion Company? - 24/7 Wall St.", "META", "low", None),
    ("Apple stock rises 2% on Tuesday - Investing.com", "AAPL", "low", None),
    ("Alphabet's Earnings Are Coming. Is It a Buy? - Seeking Alpha", "GOOGL", "low", None),
]


@pytest.mark.parametrize("title,ticker,impact,kategori", CASES)
def test_classify_real_headlines(title, ticker, impact, kategori):
    c = classify(title, "Google News", ticker)
    assert c["impact"] == impact, (title, c)
    if kategori and impact != "low":
        assert c["kategori"] == kategori, (title, c)
    assert c["skal"]


def test_jobs_report_is_high():
    assert classify("Nonfarm payrolls jump 250,000 in September - Bloomberg", "Google News", "NQ=F")["kategori"] == "Jobbrapport"


def test_publisher_from_google_title():
    assert publisher("Apple beats estimates - Reuters", "Google News") == "Reuters"
    assert publisher("Fed statement", "federalreserve.gov") == "federalreserve.gov"


def test_meets_and_duplicates():
    assert meets("high") and meets("mid") and not meets("low")
    assert meets("high", "high") and not meets("mid", "high")
    prev = ["Apple beats quarterly revenue estimates on iPhone demand - Reuters"]
    assert is_duplicate("Apple beats quarterly revenue estimate on iPhone demand - CNBC", prev)
    assert not is_duplicate("Tesla recalls 2 million vehicles", prev)


def test_migration_adds_columns_to_old_db(tmp_path):
    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE news (id TEXT PRIMARY KEY, ticker TEXT, published TEXT, title TEXT, link TEXT, "
              "source TEXT, sentiment REAL, fetched TEXT)")
    c.execute("INSERT INTO news VALUES ('1','AAPL','2026-12-01','t','','s',0,'2026-12-01')")
    c.commit(); c.close()
    st = Storage(p)
    cols = st.get_news("AAPL").columns
    assert "impact" in cols and "kategori" in cols
    st.insert_news([{"id": "2", "ticker": "AAPL", "published": "2026-12-02", "title": "x", "impact": "high",
                     "kategori": "Rapport/prognos"}])
    assert st.get_news("AAPL", impact="high")["id"].tolist() == ["2"]


def test_news_job_only_focus_and_cleanup(ctx):
    st = ctx.store
    now = pd.Timestamp.now(tz="UTC").isoformat()
    st.insert_news([   # gamla nyheter från före uppgraderingen
        {"id": "o1", "ticker": "VOLV-B.ST", "published": now, "title": "Volvo reports results - Reuters", "source": "Google News"},
        {"id": "o2", "ticker": "AAPL", "published": now, "title": "3 stocks to buy now - The Motley Fool", "source": "Google News"},
        {"id": "o3", "ticker": "GEO", "published": now, "title": "Missile attack escalates conflict - Reuters", "source": "Google News geopolitik"},
    ])
    a2 = AGENTS["02"](ctx)
    a2.step(force=True, only=["news", "geopolitics"])
    df = st.get_news(limit=1000)
    assert set(df["ticker"]) <= set(ctx.config.get_path("news.focus_tickers")) | {"NQ=F", "ES=F", "MARKNAD"}
    assert df["impact"].isin(["high", "mid"]).all()
    assert "o1" not in set(df["id"]) and "o2" not in set(df["id"])
    assert df[df["id"] == "o3"]["ticker"].tolist() == ["MARKNAD"]
    per_day = df.groupby("ticker").size()
    assert (per_day <= ctx.config.get_path("news.max_per_ticker_per_day")).all()
    n1 = len(df)
    a2.step(force=True, only=["news"])                 # samma rubriker igen → dubbletter sparas inte
    assert len(st.get_news(limit=1000)) == n1


def test_s3_without_news_coverage_skips_catalyst(ctx):
    from strategy.s3_fundamental import Strategi3Fundamental
    st = ctx.store
    s = Strategi3Fundamental({"require_catalyst": True, "news_tickers": ["AAPL"]})
    r = s.news_check(st, "XYZ", {"omsattningstillvaxt": 0.05, "vinstmarginal": 0.1})
    assert r["uppfyllt"] and r["notering"] == "ingen nyhetsbevakning" and r["nyhetsbevakning"] is False
    r = s.news_check(st, "XYZ", {"omsattningstillvaxt": -0.2, "vinstmarginal": 0.1})
    assert not r["uppfyllt"] and "fallande omsättning" in r["vardefalla"]
    # bevakat bolag utan katalysator underkänns fortfarande
    r = s.news_check(st, "AAPL", {"omsattningstillvaxt": 0.05, "vinstmarginal": 0.1})
    assert not r["uppfyllt"] and r["nyhetsbevakning"] is True
