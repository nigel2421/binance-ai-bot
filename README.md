# 🤖 Deriv & Binance Crypto AI Bot
### Multi-Agent Quantitative Intelligence, Committee Consensus & Real-Time Risk Engine

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Compose](https://img.shields.io/badge/docker--compose-v2-2496ED.svg?logo=docker)](https://www.docker.com/)
[![Redis 7](https://img.shields.io/badge/redis-7.0--alpine-red.svg?logo=redis)](https://redis.io/)
[![TimescaleDB](https://img.shields.io/badge/TimescaleDB-PostgreSQL%2016-yellowgreen.svg?logo=postgresql)](https://www.timescale.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

An institutional-grade algorithmic trading platform engineered for **Binance Spot & Futures** and **Deriv Digital Options**. The system replaces fragile single-indicator strategies with an **asynchronous multi-agent committee**, combining multi-timeframe regime detection, 5 independent quantitative strategy specialists, mathematical edge verification (Expected Value & Probability Calibration), conservative anti-Martingale risk management, and live dynamic Telegram balance tracking.

---

## 📑 Detailed Documentation Guide

Explore the comprehensive technical guides for complete deep-dives into each subsystem:

| Document | Core Topics Covered |
| :--- | :--- |
| 🏗️ [**System Architecture & Infrastructure**](docs/01_SYSTEM_ARCHITECTURE.md) | Microservices container topology, Redis Pub/Sub channels, TimescaleDB, dual-mode deployment, architectural boundaries. |
| 🧠 [**Market Regimes & Strategy Specialists**](docs/02_STRATEGIES_AND_REGIMES.md) | Multi-timeframe feature calculation, regime classifier, the 5 strategy specialists, evidence-weighted consensus. |
| 🛡️ [**Risk Management & Execution Engine**](docs/03_RISK_AND_EXECUTION_ENGINE.md) | Conservative fixed-fractional sizing, anti-Martingale rules, correlation caps, EV engine, paper vs live execution, kill-switch. |
| 📊 [**Analytics, Learning & Reputation**](docs/04_ANALYTICS_LEARNING_AND_REPUTATION.md) | Strategy reputation scorecards, 9-stage trade funnel diagnostics, online adaptive learning, synthetic dataset seeding. |
| 🖥️ [**Web Dashboard & Telegram Notifier**](docs/05_DASHBOARD_AND_TELEGRAM.md) | Interactive glassmorphism web dashboard (`:8000` / `:8080`), live crypto radar, dynamic balance tracking, dual USD/KES currency alerts. |
| 🚀 [**Deployment, Operations & CLI Guide**](docs/06_DEPLOYMENT_AND_OPERATIONS.md) | Docker Compose setup, standalone execution, PM2 process management, CLI diagnostic commands, VPS deployment guide. |
| ☸️ [**Kubernetes in Docker Guide**](docs/07_KUBERNETES_GUIDE.md) | Enterprise Kubernetes deployment in Docker Desktop, self-healing pods, single-replica locks, and automated Kustomize scripts. |

---

## ⚡ Core System Highlights

```mermaid
flowchart LR
    A[Market Ingestion\nBinance & Deriv WS] --> B[Regime Classifier\nUPTREND, RANGING, DOWNTREND]
    B --> C[5 Strategy Specialists\nTrend, Momentum, Breakout, Reversion, Structure]
    C --> D[Evidence-Weighted\nConsensus Engine]
    D --> E[Expected Value (EV)\n& Probability Calibration]
    E --> F[Crypto Risk Manager\n1.5% Stake & Correlation Caps]
    F --> G[Execution Engine\nPaper Simulator / Live APIs]
    G --> H[Web Dashboard\n& Dynamic Telegram Alerts]
```

### 1. Multi-Agent Committee Architecture
- **5 Independent Strategy Agents**: `CryptoTrendAgent`, `CryptoMomentumAgent`, `CryptoBreakoutAgent`, `CryptoMeanReversionAgent`, and `CryptoStructureAgent`.
- **Regime Intelligence**: Dynamically classifies markets into `STRONG_UPTREND`, `UPTREND`, `STRONG_DOWNTREND`, `DOWNTREND`, and `RANGING`, filtering strategies so they only trade their target environments.
- **Evidence-Weighted Consensus**: Avoids naive majority voting. Employs evidence family deduplication and produces `CONFLICTED` veto states when opposing strategies clash.

### 2. Rigorous Capital Preservation
- **Conservative Fixed-Fractional Sizing**: Risk is limited to **1.0% to 1.5%** of balance per position.
- **Strictly Anti-Martingale**: Absolute ban on doubling stakes, grid averaging down, or Kelly Criterion over-leveraging.
- **Mathematical Edge Requirement**: Trades are only permitted if $EV = P_{\text{calibrated}} \times \text{Payout} - \text{Stake} > 0$ with a $+3\%$ probability safety buffer above breakeven.
- **Circuit Breakers & Hard Halts**: Automatic halts on 5% daily drawdown or 10% peak-to-trough equity reduction.

### 3. Real-Time Telemetry & Operations
- **Interactive Web Dashboard**: Glassmorphism dark-mode UI on **Port 8000** displaying live Binance ticker prices, KES currency equivalents, win rate, expectancy, and funnel bottlenecks.
- **Dynamic Telegram Balance Tracking**: Telegram alerts display live account equity that drops upon order open and jumps with profit upon settlement.
- **Instant Kill-Switch**: Single-click termination of all open positions across all exchanges via web dashboard, REST API, or CLI.

---

## 🚀 Quick Start (Docker Compose)

### 1. Clone & Configure Environment
```bash
git clone https://github.com/nigel2421/binance-ai-bot.git
cd binance-ai-bot
cp .env.example .env
```
*(Open `.env` and configure your Binance/Deriv API keys and Telegram credentials)*

### 2. Launch the Microservices Stack
```bash
docker-compose up -d --build
```

### 3. Open the Web Dashboard
Navigate to **`http://localhost:8000`** in your browser.

---

## 💻 Standalone Execution (Local Python)

If running without Docker:
```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run paper trading session for 1 hour
python main.py --paper 3600

# 3. Access standalone dashboard
# http://localhost:8080
```

---

## 🛠️ CLI Diagnostic Commands

Test and inspect individual bot components:
```bash
# Inspect live cross-market opportunity rankings:
python main.py --opportunities

# Inspect multi-agent consensus for a symbol:
python main.py --inspect-consensus cryBTCUSD

# Inspect strategy specialist signals:
python main.py --inspect-strategies BTCUSDT

# Run system health diagnostics:
python scripts/healthcheck.py

# Emergency kill-switch:
python scripts/emergency_kill.py
```

---

## 📜 Project Structure

```
binance-ai-bot/
├── docs/                         # 📑 Detailed Architectural & Operational Guides
│   ├── 01_SYSTEM_ARCHITECTURE.md
│   ├── 02_STRATEGIES_AND_REGIMES.md
│   ├── 03_RISK_AND_EXECUTION_ENGINE.md
│   ├── 04_ANALYTICS_LEARNING_AND_REPUTATION.md
│   ├── 05_DASHBOARD_AND_TELEGRAM.md
│   └── 06_DEPLOYMENT_AND_OPERATIONS.md
├── docker/                       # 🐳 Dockerfiles for App & Web Gateway
├── config/                       # ⚙️ Persistent SQLite Journal & Sessions
├── scripts/                      # 🛠️ Healthchecks, Deployment & Kill-Switches
├── src/
│   ├── agents/                   # Microservice runners (core, execution, analytics)
│   ├── analytics/                # Performance, reputation, funnel, and EV engines
│   ├── api/                      # Binance, Deriv, and FastAPI Gateway
│   ├── common/                   # Redis pub/sub event bus
│   ├── consensus/                # Evidence-weighted committee consensus
│   ├── execution/                # Paper trade engine, proposal & contract selector
│   ├── features/                 # Multi-timeframe indicator & structure calculation
│   ├── market/                   # Multi-timeframe candle storage & streams
│   ├── risk/                     # Position sizing & portfolio risk manager
│   ├── strategy/                 # The 5 independent strategy specialists
│   ├── utils/                    # Telegram notifier & FX conversion
│   └── web/                      # Real-time dashboard static assets & backend
├── docker-compose.yml            # 🚢 Microservices stack orchestration
├── main.py                       # 🚀 Monolithic CLI runner
└── requirements.txt              # 📦 Python dependencies
```

---

## ⚖️ License
Distributed under the MIT License. See `LICENSE` for more information.
