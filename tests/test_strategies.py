"""Tester för strategi 1–3, volymlarm, insynshandel och notiser (helt offline)."""
import json

import numpy as np
import pandas as pd
import pytest

from agents import AGENTS
from core.base_agent import Context
from core.bus import MessageBus
from core.config import load_config
from core.storage import Storage
from data_sources import insider, macro
from strategy.liquidity import Level, run_engine
from analysis.volume import daily_volume_alert, intraday_volume_alerts

P = {"fvg_lookback_bars": 30, "max_bars_to_trigger": 24, "rr": 2.0, "max_hold_bars": 96, "require_smt": True}
IDX = pd.date_range("2026-01-05 14:00", periods=12, freq="5min", tz="UTC")


def mk(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=IDX[:len(rows)]).assign(volume=1)


def lvl(price=100.0):
    return [Level("london_high", "d", "high", price, IDX[0], IDX[-1] + pd.Timedelta(days=1))]


UP = [[96, 97, 95.8, 96.8], [96.8, 98, 96.9, 97.9], [97.9, 99.5, 98.2, 99.4]]   # bullish FVG 97–98.2
PAIR_OK = mk([[48, 48.5, 47.9, 48.3]] * 12)                                    # paret når aldrig 50


@pytest.fixture()
def ctx(tmp_path):
    cfg = load_config(demo=True)
    cfg["general"]["db_path"] = str(tmp_path / "db" / "agents.db")
    cfg["general"]["reports_dir"] = str(tmp_path / "reports")
    store = Storage(cfg["general"]["db_path"])
    return Context(cfg, store, MessageBus(store))


# ---------------------------------------------------------------- strategi 1/2: regler
def test_sweep_smt_ifvg_gives_short():
    a = mk(UP + [[99.4, 100.6, 99.0, 99.2], [99.2, 99.3, 97.5, 97.6], [97.6, 97.7, 96.2, 96.5]] + [[96.5, 96.6, 95, 95.2]] * 6)
    t, _ = run_engine(a, lvl(), PAIR_OK, [Level("london_high", "d", "high", 50.0, IDX[0], IDX[-1] + pd.Timedelta(days=1))], P)
    assert len(t) == 1 and t[0].direction == -1
    assert t[0].entry == 96.5                       # första stängning med hela kroppen under FVG-botten 97
    assert t[0].stop > 100.6                        # stopp ovanför svepets veke


def test_body_close_beyond_level_invalidates():
    b = mk(UP + [[99.4, 100.6, 99.0, 100.3], [100.3, 100.4, 97.5, 97.6], [97.6, 97.7, 96.2, 96.5]] + [[96, 96.2, 95, 95.2]] * 6)
    t, _ = run_engine(b, lvl(), PAIR_OK, [Level("london_high", "d", "high", 50.0, IDX[0], IDX[-1] + pd.Timedelta(days=1))], P)
    assert t == []


def test_no_smt_when_pair_also_sweeps():
    a = mk(UP + [[99.4, 100.6, 99.0, 99.2], [99.2, 99.3, 97.5, 97.6], [97.6, 97.7, 96.2, 96.5]] + [[96.5, 96.6, 95, 95.2]] * 6)
    pair = mk([[48, 48.5, 47.9, 48.3]] * 3 + [[48.3, 50.5, 48.2, 49]] + [[48, 48.5, 47.9, 48.3]] * 8)
    t, _ = run_engine(a, lvl(), pair, [Level("london_high", "d", "high", 50.0, IDX[0], IDX[-1] + pd.Timedelta(days=1))], P)
    assert t == []


def test_no_lookahead_entry_identical_with_truncated_data():
    a = mk(UP + [[99.4, 100.6, 99.0, 99.2], [99.2, 99.3, 97.5, 97.6], [97.6, 97.7, 96.2, 96.5]] + [[96.5, 96.6, 95, 95.2]] * 6)
    pl = lambda: [Level("london_high", "d", "high", 50.0, IDX[0], IDX[-1] + pd.Timedelta(days=1))]  # noqa: E731
    full, _ = run_engine(a, lvl(), PAIR_OK, pl(), P)
    cut, _ = run_engine(a.iloc[:6], lvl(), PAIR_OK.iloc[:6], pl(), P)
    assert cut and cut[0].entry_ts == full[0].entry_ts and cut[0].entry == full[0].entry


# ---------------------------------------------------------------- volym
def test_daily_volume_alert():
    idx = pd.bdate_range("2026-01-01", periods=30)
    px = pd.DataFrame({"close": np.linspace(10, 11, 30), "volume": [1e6] * 29 + [4e6]}, index=idx)
    a = daily_volume_alert(px, 2.5, 1e4)
    assert a and a["ganger_normalt"] == 4.0
    assert daily_volume_alert(px.assign(volume=[1e6] * 30), 2.5, 1e4) is None


def test_intraday_volume_spike():
    idx = pd.date_range("2026-01-05 14:30", periods=78 * 25, freq="5min", tz="UTC")
    bars = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 100.0}, index=idx)
    bars.iloc[-1, bars.columns.get_loc("volume")] = 5000
    alerts = intraday_volume_alerts(bars, 3.0, 6.0)
    assert any(a["typ"] == "volymspik 5 min" for a in alerts)


# ---------------------------------------------------------------- insynshandel
FORM4 = """<?xml version="1.0"?><ownershipDocument><issuer><issuerTradingSymbol>AAPL</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerName>Cook Timothy</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable><nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
<transactionCoding><transactionCode>P</transactionCode></transactionCoding><transactionAmounts>
<transactionShares><value>10000</value></transactionShares><transactionPricePerShare><value>200</value></transactionPricePerShare>
</transactionAmounts></nonDerivativeTransaction><nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
<transactionCoding><transactionCode>M</transactionCode></transactionCoding><transactionAmounts>
<transactionShares><value>5</value></transactionShares><transactionPricePerShare><value>1</value></transactionPricePerShare>
</transactionAmounts></nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""


class FakeResp:
    def __init__(self, content=b"", js=None, text=""):
        self.content, self._js, self.text, self.status_code, self.ok = content, js, text, 200, True

    def json(self):
        return self._js

    def raise_for_status(self):
        pass


class FakeSession:
    def get(self, url, **kw):
        if url.endswith("index.json"):
            return FakeResp(js={"directory": {"item": [{"name": "xslF345X05/form4.xml"}, {"name": "form4.xml"}]}})
        return FakeResp(content=FORM4.encode())


def test_sec_form4_parse_only_open_market():
    rows = insider.sec_parse_form4(FakeSession(), 320193, "000032019326000001")
    assert len(rows) == 1 and rows[0]["typ"] == "KÖP" and rows[0]["varde"] == 2_000_000 and rows[0]["roll"] == "CEO"


def test_fi_rows_matching_and_types():
    df = pd.DataFrame([
        {"publicerad": "2026-12-10", "emittent": "AB Volvo (publ)", "person": "A", "roll": "VD", "karaktar": "Förvärv",
         "datum": "2026-12-09", "antal": "10 000", "pris": "250,50", "valuta": "SEK", "status": ""},
        {"publicerad": "2026-12-10", "emittent": "Investor AB", "person": "B", "roll": "Styrelse", "karaktar": "Avyttring",
         "datum": "2026-12-09", "antal": "1 000", "pris": "300", "valuta": "SEK", "status": ""},
        {"publicerad": "2026-12-10", "emittent": "Okänt Bolag AB", "person": "C", "roll": "VD", "karaktar": "Förvärv",
         "datum": "2026-12-09", "antal": "1", "pris": "1", "valuta": "SEK", "status": ""},
        {"publicerad": "2026-12-10", "emittent": "AB Volvo (publ)", "person": "D", "roll": "VD", "karaktar": "Tilldelning",
         "datum": "2026-12-09", "antal": "5", "pris": "0", "valuta": "SEK", "status": ""},
    ])
    rows = insider.fi_to_rows(df, {"VOLV-B.ST": "Volvo B", "INVE-B.ST": "Investor B"}, {})
    assert [(r["ticker"], r["typ"]) for r in rows] == [("VOLV-B.ST", "KÖP"), ("INVE-B.ST", "SÄLJ")]
    assert rows[0]["varde"] == pytest.approx(2_505_000)


def test_eurostat_jsonstat_sparse():
    j = {"id": ["freq", "geo", "time"], "size": [1, 1, 3], "dimension": {"time": {"category": {
         "index": {"2024-01": 0, "2024-02": 1, "2024-03": 2}}}}, "value": {"0": 8.1, "2": 8.4}}
    s = macro.parse_jsonstat2(j)
    assert list(s.values) == [8.1, 8.4] and s.index[-1] == pd.Timestamp("2024-03-01")


# ---------------------------------------------------------------- strategi 3
def test_s3_full_signal(ctx):
    from strategy.s3_fundamental import Strategi3Fundamental
    st = ctx.store
    for t, pe in (("AAA", 8.0), ("BBB", 25.0), ("CCC", 30.0)):
        st.upsert_fundamentals(t, {"pe_ttm": pe, "p_b": pe / 5, "ev_ebitda": pe / 2, "vinsttillvaxt": 0.1,
                                   "fritt_kassaflode": 1e9, "borsvarde": 1e10 * pe / 8}, "2026-12-01", "test")

    class Uni:
        def stocks(self): return ["AAA", "BBB", "CCC"]
        def sector(self, t): return "Tech"
    st.kv_set("flow:AAA", {"riktning": "UPP", "antal_ovanliga": 3, "nettoriktning": 0.7})
    st.insert_insider([{"id": "x1", "ticker": "AAA", "land": "USA", "datum": pd.Timestamp.today().strftime("%Y-%m-%d"),
                        "person": "P", "roll": "CEO", "typ": "KÖP", "antal": 1000.0, "pris": 10.0, "varde": 1e4,
                        "valuta": "USD", "kalla": "test"}])
    st.insert_news([{"id": "n1", "ticker": "AAA", "published": "2026-12-10", "title": "AAA wins major contract",
                     "link": "", "source": "t", "sentiment": 0.5}])
    res = Strategi3Fundamental({"min_score": 3, "discount_vs_sector": 0.2}).scan(st, Uni())
    assert res["kandidater"] == ["AAA"]
    sig = res["signaler"][0]
    assert sig["action"] == "KÖP" and sig["status"] == "NY SIGNAL", sig


# ---------------------------------------------------------------- notiser och facit
def test_notifications_and_journal(ctx, monkeypatch):
    sent = []
    monkeypatch.setattr("agents.agent_00_projektledare.notify", lambda cfg, title, lines, priority="default": sent.append((title, lines)))
    bus = ctx.bus
    bus.publish("03", "00", "volume.alert", {"larm": [{"ticker": "SPY", "namn": "SPY", "typ": "dagsvolym", "volym": 3e8,
                                                        "snitt": 8e7, "ganger_normalt": 3.8, "kursforandring": -0.02}]})
    bus.publish("02", "00", "insider.new", {"affarer": [{"ticker": "VOLV-B.ST", "typ": "KÖP", "person": "VD", "roll": "VD",
                                                          "antal": 100000.0, "pris": 250.0, "varde": 25e6, "valuta": "SEK",
                                                          "datum": "2026-12-10", "kalla": "Finansinspektionen"}]})
    bus.publish("01", "00", "risk.review", {"signalgranskning": [{
        "ticker": "NQ=F", "namn": "NQ", "ursprungligt_forslag": "SÄLJ", "slutligt_forslag": "SÄLJ", "beslut": "GODKÄND",
        "strategi": "s1_intraday", "tidsram": "5m", "status": "NY SIGNAL", "entry": 21000.0, "stop": 21050.0,
        "mal": 20900.0, "max_positionsstorlek": 0.05, "invandningar": []}]})
    AGENTS["00"](ctx).run()
    titles = [t for t, _ in sent]
    assert any("Ovanlig volym" in t for t in titles)
    assert any("Insynshandel" in t for t in titles)
    assert any("Nya signaler" in t for t in titles)
    sent.clear()
    AGENTS["00"](ctx).run()                      # samma signal ska inte skickas två gånger
    assert not any("Nya signaler" in t for t, _ in sent)
