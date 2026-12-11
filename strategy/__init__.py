"""Strategiregister. Lägg till din egen strategi här."""
from .base import MarketContext, Strategy
from .exempel_sma import ExempelSMA

STRATEGIES: dict[str, type[Strategy]] = {
    ExempelSMA.name: ExempelSMA,
    # "min_strategi": MinStrategi,
}


def load_strategy(name: str, params: dict) -> Strategy:
    if name not in STRATEGIES:
        raise KeyError(f"Okänd strategi '{name}'. Tillgängliga: {list(STRATEGIES)}")
    return STRATEGIES[name](**params)


__all__ = ["MarketContext", "Strategy", "STRATEGIES", "load_strategy"]
