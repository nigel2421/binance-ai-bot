# 🛡️ Risk Management & Execution Engine

The Risk and Execution Engine (`src/risk/crypto_risk_manager.py` and `src/execution/`) is the central capital preservation authority of the system. It enforces mathematical edge verification, conservative position sizing, portfolio exposure limits, and emergency kill-switches.

---

## 1. Absolute Risk Guardrails & VETO Power

The Risk Manager operates with autonomous **VETO authority**: even if the consensus engine produces a 100% bullish score, the trade will be rejected if risk constraints are not satisfied.

### Hard Constraints:
1. **Conservative Sizing**: Default **1.0% to 1.5%** paper balance risk per trade.
2. **Strictly Anti-Martingale**:
   - 🚫 **NO** doubling stake after losses.
   - 🚫 **NO** Kelly Criterion over-leveraging.
   - 🚫 **NO** grid averaging down into losing positions.
3. **Correlation Caps**: Maximum **2 open positions** across highly correlated crypto assets (e.g. BTC and ETH) to avoid concentrated directional exposure.
4. **Maximum Concurrent Positions**: Hard ceiling of **3 concurrent trades**.
5. **Daily Loss Halt**: Trading immediately ceases if daily losses reach **5.0%** of starting balance.
6. **Maximum Drawdown Circuit Breaker**: If equity drops **10.0%** from peak equity, the system disarms all trading and locks execution.

---

## 2. Fixed-Fractional Position Sizing

Position sizes are dynamically sized based on equity and strategy confidence:

$$\text{Stake} = \min\left(\text{MaxStake}, \max\left(\text{MinStake}, \text{Balance} \times \text{RiskPct}\right)\right)$$

### Default Sizing Matrix:
| Setup Confidence | Risk % of Balance | Stake on $1,000 Balance |
| :--- | :--- | :--- |
| **`0.50 - 0.74`** | 1.0% | **$10.00** |
| **`0.75 - 0.84`** | 1.5% | **$15.00** |
| **`0.85 - 1.00`** | 2.0% | **$20.00** |

---

## 3. Mathematical Edge & Expected Value Engine (`src/execution/expected_value_engine.py`)

No trade is placed based on intuition. The bot calculates expected value ($EV$) using calibrated win probabilities:

$$EV = \left(P_{\text{calibrated}} \times \text{Payout}\right) - \text{Stake}$$

### Probability Calibration & Edge Buffer:
To prevent overconfidence bias from technical indicators, raw consensus scores pass through `ProbabilityCalibrator`:
- **Breakeven Probability ($P_{be}$)**:
  $$P_{be} = \frac{\text{Stake}}{\text{Payout}}$$
  *(e.g., for a $10 stake paying $19.50, $P_{be} = 51.28\%$)*
- **Edge Safety Margin ($EV_{margin}$)**:
  A trade is only approved if:
  $$P_{\text{calibrated}} \ge P_{be} + 0.03 \quad (+3\%\text{ edge buffer})$$
- If $EV \le 0$, the trade is marked `NEGATIVE_EV` and rejected at the gate.

---

## 4. Dual Execution Engine

### Mode 1: High-Fidelity Paper Trading Simulation (`src/execution/paper_trade_engine.py`)
- Emulates live Deriv digital options and Binance spot execution.
- Generates unique order IDs (`paper_<timestamp>`).
- Records contracts with exact entry prices, duration (e.g. 45s or 1m), payout terms, and target exits.
- **Dynamic Accounting Model**:
  1. **Order Open**: Stake is deducted immediately from current balance.
  2. **Order Settlement**:
     - **WON**: Full payout ($Stake \times 1.95$) is credited back (net profit = payout - stake).
     - **LOST**: Stake is absorbed (no credit, balance stays at post-deduction level).
- Logs every trade into SQLite (`config/trade_journal.db`) and TimescaleDB.

### Mode 2: Live Execution Engine
- Interacts with **Binance REST API** for spot market orders via HMAC SHA256 authenticated signatures.
- Interacts with **Deriv WebSocket API** for digital options contract proposals and purchases (`buy` action).
- Enforces exchange lot size, tick size, and minimum notional filters before transmitting orders.

---

## 5. Emergency Kill-Switch & Circuit Breakers

The system features multi-tiered emergency controls for immediate risk neutralization:

```mermaid
sequenceDiagram
    participant User as Trader / Dashboard
    participant API as Web Gateway (:8000)
    participant Bus as Redis Event Bus
    participant Risk as Execution Risk Engine
    participant Exch as Binance & Deriv APIs

    User->>API: POST /api/v1/emergency/kill-all
    API->>Bus: Publish "KILL_ALL_POSITIONS" on system:alerts
    Bus->>Risk: Receive kill command
    Risk->>Exch: Cancel all open orders
    Risk->>Risk: Close active paper positions & trigger Circuit Breaker
    Risk->>Bus: Publish "EMERGENCY_KILL_COMPLETE"
    Risk->>User: Telegram Alert: "🛑 KILL-SWITCH ACTIVATED"
```

### Manual Trigger Commands:
1. **Via Web Dashboard**: Click the red **`🛑 KILL ALL`** button in the header.
2. **Via REST API**:
   ```bash
   curl -X POST http://localhost:8000/api/v1/emergency/kill-all
   ```
3. **Via CLI Script**:
   ```bash
   python scripts/emergency_kill.py
   ```
