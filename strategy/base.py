"""Gränssnitt för strategier. Din egen strategi ärver från Strategy.

Regeln som håller backtestet ärligt:
    generate_positions() får för datum t bara använda information som var känd vid
    stängning dag t. Backtestet handlar sedan på NÄSTA dags kurs (positionen förskjuts
    en dag). Agent 01 kontrollerar detta automatiskt (se agent_01 'framtidsläcka').
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import pandas as pd


@dataclass
class MarketContext:
    """Det strategin får se utöver instrumentets egen kurs."""
    macro: dict[str, pd.Series] = field(default_factory=dict)       # t.ex. "T10Y2Y", "DFEDTARU"
    indicators: dict[str, pd.Series] = field(default_factory=dict)  # stängningskurs för ^VIX, DX-Y.NYB …
    symbol: str = ""
    kind: str = ""


class Strategy(ABC):
    name: str = "namnlös"
    description: str = ""

    def __init__(self, **params):
        self.params = params

    @abstractmethod
    def generate_positions(self, px: pd.DataFrame, mctx: MarketContext) -> pd.Series:
        """Returnera önskad exponering per datum: 0 = ingen position, 1 = full position
        (mellanliggande värden tillåtna, -1 = blankning om du vill stödja det)."""

    def explain(self, px: pd.DataFrame, mctx: MarketContext) -> list[str]:
        """Valfritt: skäl till dagens signal, i klartext (visas i rapporten)."""
        return []
