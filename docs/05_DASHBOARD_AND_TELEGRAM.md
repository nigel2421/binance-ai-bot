# 🖥️ Web Dashboard & Telegram Notifier

The bot provides two primary operational interfaces:
1. **Interactive Real-Time Web Dashboard**: Mobile-responsive browser interface running on **Port 8000** (or Port 8080 standalone).
2. **Instant Telegram Notifier**: High-priority real-time message stream with dynamic account balance tracking in both **USD** and **Kenyan Shillings (KES)**.

---

## 1. Web Dashboard Overview (`src/web/static/index.html`)

The dashboard is designed with a premium, glassmorphism dark-mode aesthetic, providing continuous live streaming telemetry via async REST polling and WebSocket events.

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ 🤖 DERIV & BINANCE CRYPTO AI BOT  💱 1 USD = KSh 129.51  [PAPER TRADING] [TELEGRAM ACTIVE]│
│ [📨 Test Telegram]  [🌱 Seed History]  [🛑 KILL ALL]                                    │
├───────────────────┬───────────────────┬───────────────────┬──────────────────────────────┤
│ Net Paper PnL     │ Win Rate          │ Profit Factor     │ Peak Drawdown                │
│ $333.75           │ 63.4%             │ 1.74              │ $48.00 (4.5%)                │
│ KSh 43,224.47     │ 71 Wins / 41 Loss │ Exp: $2.98        │ Total Evals: 182             │
├───────────────────┴───────────────────┴───────────────────┴──────────────────────────────┤
│ 📡 Live Crypto Market Quality & Price Radar (9 Monitored Pairs)                          │
│ ┌───────────────┐ ┌───────────────┐ ┌───────────────┐ ┌───────────────┐                  │
│ │ cryBTCUSD     │ │ cryETHUSD     │ │ crySOLUSD     │ │ cryBCHUSD     │                  │
│ │ $65,420.50    │ │ $3,450.20     │ │ $148.80       │ │ $485.10       │                  │
│ │ KSh 8.47M     │ │ KSh 446.8K    │ │ KSh 19.2K     │ │ KSh 62.8K     │                  │
│ │ Quality: 95.2 │ │ Quality: 91.5 │ │ Quality: 88.0 │ │ Quality: 94.5 │                  │
│ └───────────────┘ └───────────────┘ └───────────────┘ └───────────────┘                  │
├───────────────────────────────────────────────────┬──────────────────────────────────────┤
│ 🏆 Strategy Specialist Reputation Scorecard       │ 🌪️ Trade Funnel Bottlenecks          │
│ • CryptoTrendAgent       72.4% WR  $185.00 PnL    │ #1 LOW_OPPORTUNITY_SCORE  (42.1%)    │
│ • CryptoMomentumAgent    65.0% WR  $98.50  PnL    │ #2 CONFLICTED_DIRECTION   (28.4%)    │
│ • CryptoStructureAgent   61.5% WR  $50.25  PnL    │ #3 NEGATIVE_EV            (18.2%)    │
├───────────────────────────────────────────────────┴──────────────────────────────────────┤
│ 💼 Real-Time Binance Wallet Balances (SPOT Account)                                      │
│ • USDT: Free 1,000.00 | Locked 0.00 | Total 1,000.00                                     │
│ • BTC:  Free 0.045000 | Locked 0.00 | Total 0.045000                                     │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

### Dashboard Panels & Features:
1. **Top KPI Ribbon**: Real-time display of Net Paper PnL, Observed Win Rate, Profit Factor, Expectancy, and Peak Drawdown in USD and KES.
2. **Live Crypto Price & Quality Radar**: Monitored pairs (`cryBTCUSD`, `cryETHUSD`, `crySOLUSD`, `cryXRPUSD`, `cryLTCUSD`, `cryBCHUSD`, `cryADAUSD`, `cryAVAXUSD`, `cryETHBTC`) showing live Binance tickers, regime badges, and quality score progress bars.
3. **Strategy Reputation Table**: Detailed metrics per agent showing trades, win rate, expectancy, and sample statistical reliability.
4. **Trade Funnel Bottlenecks**: Highlights the top rejection gates preventing trades from firing.
5. **Binance Balance Widget**: Live query of spot wallet non-zero asset balances.
6. **Action Controls**:
   - **`📨 Test Telegram`**: Instantly delivers a test message to your configured Telegram channel.
   - **`🌱 Seed History`**: Generates synthetic backtest records for validation.
   - **`🛑 KILL ALL`**: Broadcasts an emergency position closure signal to all platforms.

---

## 2. Telegram Alert System (`src/utils/telegram_notifier.py`)

The bot integrates directly with the Telegram Bot API (`https://api.telegram.org/bot<TOKEN>/sendMessage`), providing HTML-formatted notifications.

### 1. Dynamic Balance Tracking Engine
Previously, trading bots sent static balances or only updated hours later. This bot employs a **live dynamic balance tracking model**:

```
[TRADE OPENED]  ───▶ Stake ($10.00) deducted immediately ───▶ Balance: $990.00
      │
      ├── (If Trade Settles as WON)
      │     └─▶ Full payout ($19.50) credited back      ───▶ Balance: $1,009.50 (+$9.50 net)
      │
      └── (If Trade Settles as LOST)
            └─▶ Stake absorbed (no credit added)        ───▶ Balance: $990.00   (-$10.00 net)
```

The user sees the balance drop when capital is placed at risk, and recover with profit on a win.

---

## 3. Telegram Notification Templates

### A. Trade Opened Notification
```html
⚡ <b>CRYPTO PAPER TRADE OPENED</b>

• <b>Symbol:</b> <code>BTCUSDT</code>
• <b>Direction:</b> 🟢 <b>BUY (CALL)</b>
• <b>Stake:</b> $10.00 (Ksh 1,295.10)
• <b>Potential Payout:</b> $19.50 (Ksh 2,525.47)
• <b>Opportunity Score:</b> 82.5 / 100
• <b>Expected Value (EV):</b> +$1.45

💰 <b>Account Balance:</b> <b>$990.00 (Ksh 128,216.05)</b>
⏱️ <b>Status:</b> Position active (monitoring settlement...)
```

### B. Trade Settled Notification (WON)
```html
🎯 <b>TRADE SETTLED: WON</b> 🟢

• <b>Symbol:</b> <code>BTCUSDT</code>
• <b>Net PnL:</b> <b>+$9.50 (Ksh 1,230.36)</b>
• <b>Spot Entry:</b> $65,420.00
• <b>Spot Exit:</b> $65,510.50
• <b>Duration:</b> 45s

💰 <b>Account Balance:</b> <b>$1,009.50 (Ksh 130,741.87)</b>
```

### C. Trade Settled Notification (LOST)
```html
🛑 <b>TRADE SETTLED: LOST</b> 🔴

• <b>Symbol:</b> <code>ETHUSDT</code>
• <b>Net PnL:</b> <b>-$10.00 (Ksh 1,295.11)</b>
• <b>Spot Entry:</b> $3,450.00
• <b>Spot Exit:</b> $3,442.10
• <b>Duration:</b> 45s

💰 <b>Account Balance:</b> <b>$999.50 (Ksh 129,446.76)</b>
```

### D. Emergency Kill Notification
```html
🚨 <b>EMERGENCY KILL-SWITCH BROADCASTED</b> 🚨

• <b>Action:</b> ALL open positions terminated immediately
• <b>Closed Positions:</b> 3
• <b>System State:</b> CIRCUIT_BREAKER_LOCKED
• <b>Reason:</b> Manual operator trigger via Dashboard
```

---

## 4. Live Dual Currency Conversion (USD to KES)

The bot queries the Open Exchange Rates API (`https://open.er-api.com/v6/latest/USD`) and maintains a 5-minute memory cache:
- Automatically converts every dollar metric to Kenyan Shillings (**KSh**).
- Fallback rate of `129.50` is used if the external currency API is unreachable.
