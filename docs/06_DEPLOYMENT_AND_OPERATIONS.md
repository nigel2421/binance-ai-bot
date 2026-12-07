# 🚀 Deployment, Operations & CLI Guide

This guide details how to configure, deploy, operate, and troubleshoot the **Deriv & Binance Crypto AI Bot** across both local development environments and production Linux VPS servers.

---

## 1. Environment Configuration (`.env`)

Create a `.env` file in the project root by copying `.env.example`:

```bash
cp .env.example .env
```

### Essential Configuration Variables:
```ini
# --- Operational Mode ---
DRY_RUN=true                    # true for Paper Trading, false for Live Capital
LIVE_TRADING=false              # Master kill-switch safety lock
LOG_LEVEL=INFO

# --- Binance API Credentials ---
BINANCE_API_KEY=your_binance_api_key_here
BINANCE_API_SECRET=your_binance_api_secret_here

# --- Deriv API Credentials ---
DERIV_APP_ID=1089
DERIV_API_TOKEN=your_deriv_api_token_here

# --- Telegram Real-Time Notifications ---
TELEGRAM_ENABLED=true
TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRstuVWXyz
TELEGRAM_CHAT_ID=your_telegram_chat_id_here

# --- Risk & Position Limits ---
INITIAL_BALANCE=1000.0
MAX_RISK_PER_TRADE_PCT=0.015     # 1.5% balance risk per trade
MAX_OPEN_POSITIONS=3
MAX_DAILY_DRAWDOWN_USD=50.0

# --- Database & Redis URLs (For Docker Stack) ---
DATABASE_URL=postgresql+asyncpg://quant_admin:quant_super_secret_2026@trade-postgres:5432/trading_db
REDIS_URL=redis://trade-redis:6379/0
```

---

## 2. Running via Docker Compose (Recommended)

The microservices stack is orchestrated via Docker Compose:

### 1. Build & Start All Services
```bash
docker-compose up -d --build
```

### 2. Verify Container Health
```bash
docker-compose ps
```
All containers (`trade-postgres`, `trade-redis`, `trade-core`, `trade-execution-risk`, `trade-analytics`, `trade-gateway`) should report status `Up` or `healthy`.

### 3. View Service Logs
```bash
# View all logs in real-time
docker-compose logs -f

# Follow a specific service
docker-compose logs -f trade-core
docker-compose logs -f trade-execution-risk
docker-compose logs -f trade-analytics
```

### 4. Restarting Services
```bash
# Restart the entire stack
docker-compose restart

# Restart execution and analytics services
docker-compose restart trade-execution-risk trade-analytics
```

### 5. Accessing the Dashboard
Open your web browser at:
👉 **`http://localhost:8000`**

---

## 3. Running Standalone (Local Python Environment)

If you prefer to run the bot without Docker:

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Launch the Bot
```bash
# Run paper trading for 1 hour (3600 seconds)
python main.py --paper 3600
```
The standalone web dashboard will automatically launch at **`http://localhost:8080`**.

### 3. Running as a Daemon with PM2 (Windows or Linux)
A Node.js process wrapper [`run_bot.js`](file:///c:/Users/user/Documents/trading/binance%20ai%20bot/run_bot.js) is provided to manage the bot reliably under PM2 without Python PATH conflicts:
```bash
npx pm2 start ecosystem.config.js
npx pm2 list
npx pm2 logs deriv-crypto-ai-bot
```

---

## 4. CLI Inspection & Diagnostic Tools

`main.py` provides command-line flags to inspect individual modules without launching full trade execution:

### A. Live Cross-Market Opportunity Ranking
Inspect live opportunity scores across all 9 monitored crypto pairs:
```bash
python main.py --opportunities
```

### B. Detailed Consensus Committee Breakdown
Inspect the exact votes, evidence families, and consensus confidence for a specific symbol:
```bash
python main.py --inspect-consensus cryBTCUSD
```

### C. Strategy Specialist Breakdown
Inspect the individual signal outputs from each of the 5 strategy agents:
```bash
python main.py --inspect-strategies BTCUSDT
```

---

## 5. Health Checks & Emergency Controls

### Automated System Health Check
Run the standalone health check script to verify WebSocket latency, Redis connection, and database integrity:
```bash
python scripts/healthcheck.py
```

### Manual Emergency Kill-Switch
To immediately close all active positions and halt trading across all connected exchanges:
```bash
python scripts/emergency_kill.py
```

---

## 6. VPS Production Deployment (Ubuntu Linux)

A deployment script and systemd service file are included:

1. Copy repository to your VPS:
   ```bash
   scp -r . user@your_vps_ip:/opt/deriv-crypto-bot
   ```
2. Run automated VPS setup:
   ```bash
   cd /opt/deriv-crypto-bot
   python scripts/deploy_vps.py
   ```
3. Enable and start the systemd unit:
   ```bash
   sudo cp deriv-bot-web.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable deriv-bot-web
   sudo systemctl start deriv-bot-web
   sudo systemctl status deriv-bot-web
   ```

---

## 7. Troubleshooting & FAQs

### Q: Why does the dashboard show $0.00 or 0 trades after clearing synthetic records?
- **Root Cause**: On Windows and Docker WSL mounts, running `VACUUM` or deleting SQLite database files recreates the underlying file inode. Running Docker containers retain open file handles to the old inode.
- **Fix**: Restart the execution and gateway containers:
  ```bash
  docker restart trade-execution-risk trade-gateway
  ```

### Q: Why did PM2 show "Interpreter python is NOT AVAILABLE in PATH" on Windows?
- **Root Cause**: Windows Store Python installations use protected redirection stubs that Node.js / PM2 cannot invoke directly.
- **Fix**: Use [`run_bot.js`](file:///c:/Users/user/Documents/trading/binance%20ai%20bot/run_bot.js) configured in [`ecosystem.config.js`](file:///c:/Users/user/Documents/trading/binance%20ai%20bot/ecosystem.config.js), which invokes `child_process.spawn('python', ..., {shell: true})`.

### Q: How do I change the initial paper trading balance?
- Update `INITIAL_BALANCE` in your `.env` file, or adjust `self.risk_manager = CryptoRiskManager(initial_balance=...)` in [`src/agents/execution_risk_runner.py`](file:///c:/Users/user/Documents/trading/binance%20ai%20bot/src/agents/execution_risk_runner.py).
