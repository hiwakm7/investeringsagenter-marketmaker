# Så lägger du in din egen strategi

1. Skapa `strategy/min_strategi.py`:

```python
import pandas as pd
from analysis.indicators import rsi, sma
from .base import MarketContext, Strategy


class MinStrategi(Strategy):
    name = "min_strategi"
    description = "Kort beskrivning som visas i rapporterna"

    def generate_positions(self, px: pd.DataFrame, mctx: MarketContext) -> pd.Series:
        close = px["adj_close"].fillna(px["close"])
        # Exempel: köp när RSI < 30 och kursen över SMA200, sälj när RSI > 70
        r = rsi(close)
        entry = (r < self.params.get("rsi_in", 30)) & (close > sma(close, 200))
        exit_ = r > self.params.get("rsi_ut", 70)
        pos = pd.Series(float("nan"), index=close.index)
        pos[entry] = 1.0
        pos[exit_] = 0.0
        return pos.ffill().fillna(0.0)

    def explain(self, px, mctx):
        return [f"RSI just nu: {rsi(px['close']).iloc[-1]:.0f}"]
```

2. Registrera den i `strategy/__init__.py`: `"min_strategi": MinStrategi`
3. Ändra i `config/config.toml`:

```toml
[strategy]
name = "min_strategi"
[strategy.params]
rsi_in = 30
rsi_ut = 70
```

## Det strategin har tillgång till

| Var | Innehåll |
|---|---|
| `px` | open, high, low, close, adj_close, volume för instrumentet |
| `mctx.indicators["^VIX"]`, `["DX-Y.NYB"]`, `["^GSPC"]`, `["^NDX"]`, `["^OMX"]` | stängningskurser för indikatorerna |
| `mctx.macro["DFEDTARU"]`, `["SECBREPOEFF"]`, `["DGS10"]`, `["T10Y2Y"]`, `["UNRATE"]`, `["CPIAUCSL"]` … | alla makroserier (se config) |
| `mctx.symbol`, `mctx.kind` | symbol och typ (termin/etf/råvara/krypto/aktie) |

## Regler

* Värdet för dag *t* får bara bygga på data fram till och med stängning dag *t*. Backtestet handlar
  dagen efter. Använd aldrig `shift(-1)` eller framtida värden.
* Makrodata publiceras med fördröjning (t.ex. KPI ca 2 veckor efter månadens slut). För ett
  helt ärligt backtest kan du förskjuta makroserien: `mctx.macro["CPIAUCSL"].shift(1)`.
* Agent 01 avvisar förslag om strategins historiska maxdrawdown överstiger `risk.max_backtest_drawdown`,
  om out-of-sample-resultatet är mycket sämre än in-sample, eller om det finns för få affärer.
