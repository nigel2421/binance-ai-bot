# 📊 Analytics, Learning & Strategy Reputation

The Analytics and Learning layer (`src/analytics/` and `src/agents/analytics_runner.py`) provides continuous post-trade intelligence, statistical performance metrics, trade funnel bottleneck identification, and automated strategy weight optimization.

---

## 1. Strategy Specialist Reputation Scorecards (`src/analytics/strategy_reputation.py`)

To prevent recency bias and track the true statistical significance of each strategy specialist, the bot maintains a **Reputation Scorecard**.

### Sample Size Classifications:
| Trade Count Range | Sample Status | Statistical Reliability |
| :--- | :--- | :--- |
| **`0 - 29 trades`** | `INSUFFICIENT_DATA` | Insufficient sample; high variance expected. |
| **`30 - 99 trades`** | `EARLY_SAMPLE` | Preliminary baseline; emerging patterns. |
| **`100 - 299 trades`** | `DEVELOPING` | Statistically meaningful trends. |
| **`300+ trades`** | `STATISTICALLY_USEFUL` | Full statistical confidence; representative edge. |

### Reputation Tiers & Scoring:
Each strategy receives a composite reputation rating from `0.0` to `100.0` based on:
1. **Win Rate vs Breakeven**: Observed win percentage compared to minimum breakeven hurdle ($51.3\%$).
2. **Profit Factor**: Ratio of gross profits to gross losses.
3. **Expectancy**: Average monetary yield per trade.
4. **Drawdown Resilience**: Maximum consecutive losses and equity drawdown penalty.

| Reputation Tier | Score Range | Strategy Status |
| :--- | :--- | :--- |
| **`ELITE`** | `85.0 - 100.0` | Prime candidate for elevated sizing. |
| **`RELIABLE`** | `70.0 - 84.9` | Proven consistent edge across diverse regimes. |
| **`DEVELOPING`** | `50.0 - 69.9` | Positive edge, but requires further trade samples. |
| **`UNPROVEN`** | `< 50.0` | Sub-breakeven or insufficient trade volume. |

> **Safety Rule**: The scorecard operates in `OBSERVATION_ONLY` mode until a strategy achieves `STATISTICALLY_USEFUL` status (300+ trades) to prevent premature overfitting.

---

## 2. 9-Stage Trade Funnel Analytics (`src/analytics/funnel_analytics.py`)

Every potential trade opportunity passes through a strict 9-stage funnel. If an opportunity does not execute, the exact gate of failure is logged:

```
  Stage 1: [Detected Setup]
     │
  Stage 2: [Qualified via Market Quality Q_mkt >= 50]
     │
  Stage 3: [Eligible in Strategy Regime Router]
     │
  Stage 4: [Consensus Formed (Non-Conflicted)]
     │
  Stage 5: [Contract Supported by Exchange]
     │
  Stage 6: [Price Proposal Received]
     │
  Stage 7: [Calibrated Win Probability >= Breakeven + Buffer]
     │
  Stage 8: [Positive Expected Value (EV > 0)]
     │
  Stage 9: [Risk Manager Approved (Stake Sized & Executed)]
```

### The 8 Rejection Gates:
1. **`NOT_LIVE_READY`**: Exchange stream disconnected or data feed stale.
2. **`LOW_OPPORTUNITY_SCORE`**: Composite score below qualification threshold ($< 50.0$).
3. **`CONFLICTED_DIRECTION`**: Bullish and bearish specialists clashed with equal weight.
4. **`CONTRACT_UNAVAILABLE`**: Target digital option or symbol not offered by the broker.
5. **`PROPOSAL_FAILED`**: Exchange API timed out or rejected proposal parameters.
6. **`CALIBRATION_INSUFFICIENT`**: Insufficient historical accuracy to guarantee edge.
7. **`NEGATIVE_EV`**: Calculated return is negative after broker payout haircut.
8. **`RISK_REJECT`**: Exceeded max open positions, correlation limit, or daily loss halt.

The dashboard displays the **Top Rejection Gates** in real-time to alert the trader if the bot is over-filtering or encountering exchange impediments.

---

## 3. Online Adaptive Learning Engine (`src/agents/analytics_runner.py`)

The `trade-analytics` microservice listens to Redis settlement events (`orders:closed`) and performs live weight adaptation:

- **Winning Trade Feedback**:
  The strategy specialists that voted in alignment with the winning trade receive a weight boost ($+0.02$).
- **Losing Trade Feedback**:
  The strategy specialists that voted in favor of the failed trade receive a weight penalty ($-0.03$).
- **Bounded Normalization**:
  Strategy weights are constrained between `0.50` (minimum weight) and `1.50` (maximum weight) to prevent run-away dominance of any single agent.

---

## 4. Synthetic Maturation Engine (`src/analytics/dataset_maturation.py`)

To stress-test risk models and calibrate probability curves before risking real capital, the bot includes a **Dataset Maturation Engine**:

- Can seed `N` synthetic records (e.g. 300 trades) using realistic probabilistic distributions based on historical crypto volatility.
- Validates that consecutive win/loss streaks match Monte Carlo theoretical expectations.
- Records can be wiped or generated at will using the Web Dashboard or API:
  ```bash
  curl -X POST http://localhost:8000/api/actions/seed-history -H "Content-Type: application/json" -d '{"count": 300}'
  ```

---

## 5. Global Performance KPIs (`src/analytics/performance_engine.py`)

The engine tracks comprehensive quantitative performance metrics:

- **Net PnL & Dual-Currency Equivalent**: Displayed in USD and Kenyan Shillings (KES) using live exchange rates.
- **Observed Win Rate**: Exact percentage of winning contracts ($Wins / (Wins + Losses)$).
- **Profit Factor**: Gross Profit divided by Gross Loss (Target $> 1.50$).
- **Expectancy**: Mathematical expected dollar return per trade.
- **Peak Drawdown & Drawdown %**: Peak-to-trough maximum equity loss.
- **Streak Counters**: Max consecutive wins and max consecutive losses.
