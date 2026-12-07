# 🏗️ System Architecture & Distributed Infrastructure

The **Deriv & Binance Crypto AI Bot** is an enterprise-grade quantitative trading platform. It combines multi-timeframe algorithmic analysis, independent strategy specialists, evidence-weighted committee consensus, mathematical edge validation (Expected Value & Probability Calibration), and conservative risk management into a high-throughput, microservices-based trading system.

---

## 1. High-Level Architecture Overview

```mermaid
flowchart TD
    subgraph Data Layer ["Data Ingestion & Feed"]
        B_WS["Binance Multi-Stream WebSocket\n(wss://stream.binance.com)"]
        D_WS["Deriv Crypto WebSocket\n(wss://ws.derivws.com)"]
        FX_API["Live FX Engine\n(USD to KES Cache)"]
    end

    subgraph Core Engine ["1. trade-core (Scanner & Strategies)"]
        MDE["CryptoMarketDataEngine\n(1m, 5m, 15m, 30m, 1h, 4h)"]
        FEAT["CryptoFeatureEngine\n(RSI, MACD, BB, ATR, ADX)"]
        REGIME["CryptoRegimeAgent\n(Trend, Quality, Alignment)"]
        ROUTER["StrategyRegimeRouter\n(Environment Filtering)"]
        STRATS["5 Strategy Specialists\n(Trend, Momentum, Breakout,\nReversion, Structure)"]
        CONS["CryptoConsensusEngine\n(Evidence-Weighted Aggregation)"]
        SCORE["CryptoOpportunityScorer\n(0-100 Setup Quality)"]
    end

    subgraph Event Bus ["Redis 7 Event Bus (trade-redis:6379)"]
        CH_SIG["signals:unverified"]
        CH_EXEC["orders:executed"]
        CH_CLOSE["orders:closed"]
        CH_ALERT["system:alerts"]
    end

    subgraph Execution & Risk ["2. trade-execution-risk"]
        RISK["CryptoRiskManager\n(Fixed-Fractional 1.5% Stake,\nCorrelation Caps, Drawdown Halts)"]
        EV_ENG["ExpectedValueEngine\n(EV = P*Payout - Stake)"]
        CALIB["ProbabilityCalibrator\n(Brier Score & Edge Buffer)"]
        ROUTER_ORD["Order Router\n(Paper Simulator / Live Execution)"]
        JOURNAL[("SQLite Trade Journal\nconfig/trade_journal.db")]
    end

    subgraph Analytics & Learning ["3. trade-analytics"]
        LEARN["AnalyticsLearningService\n(Online Strategy Weight Tuning)"]
        TELEGRAM["TelegramNotifier\n(Dynamic Balance Tracking,\nDual USD & KES Reporting)"]
    end

    subgraph Web & Gateway ["4. trade-gateway (FastAPI Port 8000)"]
        API["FastAPI REST & WebSocket Gateway"]
        UI["Real-Time Web Dashboard\n(Glassmorphism Dark Mode)"]
    end

    subgraph Persistent Storage ["Storage Layer"]
        PG[("TimescaleDB / PostgreSQL 16\ntrade-postgres:5432")]
    end

    %% Flow Connections
    B_WS & D_WS --> MDE
    MDE --> FEAT --> REGIME
    REGIME --> ROUTER --> STRATS
    STRATS --> CONS --> SCORE
    SCORE -->|Trade Candidates| CH_SIG

    CH_SIG --> RISK
    RISK --> EV_ENG --> CALIB --> ROUTER_ORD
    ROUTER_ORD --> JOURNAL
    ROUTER_ORD -->|Filled Order| CH_EXEC
    ROUTER_ORD -->|Position Settled| CH_CLOSE

    CH_EXEC & CH_CLOSE --> LEARN
    CH_EXEC & CH_CLOSE --> TELEGRAM
    CH_CLOSE --> PG

    JOURNAL -.-> API
    API -.-> UI
    CH_ALERT -.-> RISK
```

---

## 2. Microservices Container Topology (`docker-compose.yml`)

The platform is designed to run in a production-ready, containerized microservices topology with strict resource boundaries and decoupled asynchronous communication:

| Service Container | Image / Dockerfile | Base Command | Memory Limit | Primary Responsibility |
| :--- | :--- | :--- | :--- | :--- |
| **`trade-postgres`** | `timescale/timescaledb:latest-pg16` | Automated Init Scripts | `1750 MB` | Time-series candle storage, tick history, long-term trade persistence. |
| **`trade-redis`** | `redis:7-alpine` | `redis-server --appendonly yes` | `512 MB` | Ultra-low-latency pub/sub event bus connecting microservices. |
| **`trade-core`** | `docker/app.Dockerfile` | `python -m src.agents.trading_core_runner` | `2250 MB` | Continuous symbol scanner, multi-timeframe indicators, strategy signals, consensus ranking. |
| **`trade-execution-risk`**| `docker/app.Dockerfile` | `python -m src.agents.execution_risk_runner` | `1250 MB` | Guardrail checks, position sizing, order execution, paper position settlement, trade journaling. |
| **`trade-analytics`** | `docker/app.Dockerfile` | `python -m src.agents.analytics_runner` | `1000 MB` | Dynamic strategy weight adaptation, performance tracking, real-time Telegram alerts. |
| **`trade-gateway`** | `docker/web.Dockerfile` | `uvicorn src.api.main:app --port 8000` | `1000 MB` | High-performance FastAPI backend, REST endpoints, and interactive web dashboard. |

---

## 3. Communication Architecture & Event Bus (`src/common/bus.py`)

All microservices communicate asynchronously via Redis Pub/Sub channels using strongly-typed JSON message envelopes. This ensures that no individual agent failure halts the system.

### Core Redis Channels:
1. **`signals:unverified`**:
   - **Producer**: `trade-core`
   - **Consumer**: `trade-execution-risk`
   - **Payload**: Candidate signal with symbol, direction, composite confidence, originating strategies, and feature snapshot.
2. **`orders:executed`**:
   - **Producer**: `trade-execution-risk`
   - **Consumers**: `trade-analytics`, `trade-gateway`
   - **Payload**: Order ID, symbol, stake, entry price, open timestamp, updated account balance.
3. **`orders:closed`**:
   - **Producer**: `trade-execution-risk`
   - **Consumers**: `trade-analytics`, `trade-gateway`
   - **Payload**: Order ID, settled price, PnL, status (`WON` / `LOST`), updated strategy weights, updated account balance.
4. **`system:alerts`**:
   - **Producer**: Any service or Admin Dashboard
   - **Consumer**: All services
   - **Payload**: Emergency Kill Switch commands, circuit breaker alerts, health warnings.

---

## 4. Dual-Mode Deployment Options

### Mode A: Distributed Containerized Stack (Recommended for Production)
- Deployed via `docker-compose up -d --build`
- Independent container scaling, isolated memory limits, and automated restart policies.
- Serves the unified Web Dashboard at `http://localhost:8000`.

### Mode B: Standalone Monolithic Runner (Development & Local Testing)
- Executed directly via `python main.py --paper 3600` or managed via PM2 using `run_bot.js`.
- Runs all evaluation stages synchronously within an asyncio event loop.
- Built-in web dashboard server at `http://localhost:8080`.

---

## 5. Architectural Boundaries & Guardrails

The bot strictly enforces separation of concerns across all modules:
- **Strategy Specialists never execute trades**: They emit pure directional evidence (`BULLISH`, `BEARISH`, `NEUTRAL`).
- **Consensus Engine never sizes positions**: It aggregates multi-agent evidence into a committee verdict.
- **Risk Engine holds absolute VETO power**: An approved consensus signal can be rejected if correlation caps, daily drawdowns, or EV safety margins are breached.
- **Telegram Notifier is decoupled from trading**: It observes Redis events and never blocks execution or order placement.
