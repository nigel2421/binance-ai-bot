# 🧠 Market Regimes & Strategy Specialists

The bot relies on a **Multi-Agent Committee Architecture** rather than a single black-box model. It evaluates markets across multiple timeframes, classifies the prevailing structural regime, routes symbols only to eligible strategy specialists, and aggregates their findings using an evidence-weighted committee consensus.

---

## 1. Multi-Timeframe Feature Engine (`src/features/crypto_feature_engine.py`)

For every monitored symbol, the bot computes sliding technical features across multiple timeframes:
`1m`, `5m`, `15m`, `30m`, `1h`, and `4h`.

### Core Calculated Features:
- **Trend Indicators**: EMA ribbons (`EMA 9`, `21`, `50`, `200`), slope angles, Golden/Death Crosses.
- **Momentum Indicators**: RSI (`14`), RSI Divergence, MACD Line, MACD Signal, MACD Histogram velocity.
- **Volatility & Bands**: ATR (`14`), Average True Range %, Bollinger Bands (`20, 2`), Bollinger Bandwidth.
- **Directional Strength**: ADX (`14`), `+DI`, `-DI` directional domination metrics.
- **Market Structure**: Swing Highs, Swing Lows, Fair Value Gaps (FVG), Support/Resistance breakouts.

---

## 2. Market Regime Intelligence (`src/agents/crypto_regime_agent.py`)

Before any strategy specialist is queried, the market regime is classified to ensure strategies only trade within environments where they have an edge.

### Regime States:
| Regime | Structural Definition | Ideal Trading Action |
| :--- | :--- | :--- |
| **`STRONG_UPTREND`** | Price > EMA 21 > EMA 50 > EMA 200, ADX > 25, +DI > -DI | Trend following CALL/BUY setups |
| **`UPTREND`** | Price > EMA 50, positive slope, higher highs | Momentum pullbacks & breakout continuation |
| **`STRONG_DOWNTREND`** | Price < EMA 21 < EMA 50 < EMA 200, ADX > 25, -DI > +DI | Trend following PUT/SELL setups |
| **`DOWNTREND`** | Price < EMA 50, negative slope, lower lows | Momentum breakdowns & short continuation |
| **`RANGING`** | EMA 21 ~ EMA 50 flat, ADX < 20, Bollinger Bandwidth compressed | Mean reversion & boundary fades |
| **`UNCERTAIN`** | Conflicting signals between 1m, 5m, and 15m timeframes | Stand down / observational status |

### Market Quality Score ($Q_{mkt}$):
A composite rating from `0.0` to `100.0` calculated as:
$$Q_{mkt} = 0.35 \cdot Q_{data} + 0.25 \cdot C_{regime} + 0.20 \cdot A_{mtf} + 0.20 \cdot S_{trend}$$
- $Q_{data}$: Live data feed quality and tick gap absence.
- $C_{regime}$: Statistical confidence in regime classification.
- $A_{mtf}$: Multi-timeframe trend alignment (1m through 1h).
- $S_{trend}$: Trend strength derived from ADX and moving average divergence.

---

## 3. The 5 Strategy Specialists (`src/strategy/`)

Each strategy specialist is an independent agent with dedicated logic, specific feature requirements, and bounded signal emission.

```mermaid
classDiagram
    class BaseStrategyAgent {
        +name: str
        +evaluate(symbol, features, regime) StrategySignal
    }
    class CryptoTrendAgent {
        +evaluate()
        -check_ema_ribbon()
        -check_adx_filter()
    }
    class CryptoMomentumAgent {
        +evaluate()
        -check_rsi_divergence()
        -check_macd_velocity()
    }
    class CryptoBreakoutAgent {
        +evaluate()
        -check_donchian_break()
        -check_volume_expansion()
    }
    class CryptoMeanReversionAgent {
        +evaluate()
        -check_extreme_rsi()
        -check_bollinger_reversion()
    }
    class CryptoStructureAgent {
        +evaluate()
        -check_swing_structure()
        -check_support_resistance()
    }

    BaseStrategyAgent <|-- CryptoTrendAgent
    BaseStrategyAgent <|-- CryptoMomentumAgent
    BaseStrategyAgent <|-- CryptoBreakoutAgent
    BaseStrategyAgent <|-- CryptoMeanReversionAgent
    BaseStrategyAgent <|-- CryptoStructureAgent
```

### 1. `CryptoTrendAgent`
- **Focus**: Sustained trend direction and moving average momentum.
- **Conditions**: Fast EMA (`9`) aligned above/below medium (`21`) and slow (`50`) EMAs with ADX $> 22$.
- **Signal**: Emits `BULLISH` (CALL) in uptrends, `BEARISH` (PUT) in downtrends.

### 2. `CryptoMomentumAgent`
- **Focus**: Short-term velocity shifts and oscillator alignment.
- **Conditions**: RSI crossing key thresholds with accelerating MACD histogram slope and Rate of Change (ROC).
- **Signal**: Confirms rapid acceleration in price movement.

### 3. `CryptoBreakoutAgent`
- **Focus**: Volatility expansion following consolidation squeezes.
- **Conditions**: Price breaking 20-period Donchian highs/lows with Bollinger Bandwidth expanding from historic lows.
- **Signal**: Enters high-volatility directional expansions.

### 4. `CryptoMeanReversionAgent`
- **Focus**: Exhaustion fades and statistical overextension.
- **Conditions**: Active only in `RANGING` regimes when RSI is extreme ($< 25$ or $> 75$) and price touches outer 2.5-sigma Bollinger Bands.
- **Signal**: Emits counter-trend signals targeting reversion to the 20-period moving average.

### 5. `CryptoStructureAgent`
- **Focus**: Pure price action, market structure, and liquidity levels.
- **Conditions**: Higher-high/higher-low sequencing (BOS - Break of Structure) and retests of key order blocks.
- **Signal**: Provides structural validity to trend and breakout signals.

---

## 4. Evidence-Weighted Committee Consensus (`src/consensus/crypto_consensus_engine.py`)

Unlike primitive voting bots that take a simple majority (`3 out of 5`), this bot utilizes an **Evidence-Weighted Consensus Algorithm**:

```
                       ┌────────────────────────┐
                       │  5 Strategy Signals    │
                       └───────────┬────────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              ▼                    ▼                    ▼
     [Bullish Weight W_b]  [Bearish Weight W_s]  [Abstaining W_a]
              │                    │
              └──────────┬─────────┘
                         ▼
        ┌─────────────────────────────────┐
        │  Directional Conflict Check?    │
        │  W_b > 0.40 AND W_s > 0.40      │
        └────────────────┬────────────────┘
                         ├─────────────────────────────────────────┐
                        YES                                       NO
                         ▼                                         ▼
            Consensus = "CONFLICTED"                  Net Weight = W_b - W_s
            Trade Halted / Aborted                    Evidence Diversity Penalty
                                                      Final Consensus Score (0-1)
```

### Key Consensus Rules:
1. **Disagreement Halts Trading**: If strong bullish and bearish signals coexist simultaneously, the consensus is marked **`CONFLICTED`**, instantly vetoing the trade.
2. **Evidence Diversity Penalty**: Signals relying on the exact same underlying indicators (e.g. two strategies triggered only by RSI) receive an evidence redundancy haircut to prevent correlation bias.
3. **Weight Normalization**: Individual strategy weights are updated dynamically by the online learning engine based on historical performance.
