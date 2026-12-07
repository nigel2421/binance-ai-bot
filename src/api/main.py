"""
Production Starlette / ASGI Backend Server & WebSocket Gateway.
Serves mobile-responsive web dashboard and live trading telemetry for Binance AI Bot.
"""

import os
import sys
import time
import json
import asyncio
import sqlite3
from contextlib import asynccontextmanager
from typing import Dict, Any, List, Optional

try:
    import psutil
except ImportError:
    psutil = None

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, FileResponse, PlainTextResponse
from starlette.routing import Route, WebSocketRoute, Mount
from starlette.staticfiles import StaticFiles
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.websockets import WebSocket, WebSocketDisconnect

# Add project root to sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.config import config
from src.common.bus import MessageBus, Channel
from src.api.auth import verify_jwt_token, create_access_token, verify_password, ADMIN_USERNAME, ADMIN_PASSWORD_HASH
from src.analytics.performance_engine import PerformanceEngine
from src.analytics.strategy_reputation import StrategyReputationEngine
from src.analytics.funnel_analytics import TradeFunnelAnalytics
from src.execution.trade_journal import CryptoTradeJournal, JournalRecord
from src.api.binance_client import BinanceClient
from src.utils.telegram_notifier import TelegramNotifier

bus = MessageBus()
_bot_task: Optional[asyncio.Task] = None

@asynccontextmanager
async def lifespan(app: Starlette):
    global _bot_task
    await bus.connect()

    run_embedded = os.getenv("RUN_EMBEDDED_BOT", "true").lower() in ("1", "true", "yes")
    if run_embedded:
        from main import run_paper_trading, run_live_trading

        async def _run_loop():
            try:
                # 30-day continuous background loop
                if config.is_live_mode:
                    await run_live_trading(duration_seconds=86400 * 30)
                else:
                    await run_paper_trading(duration_seconds=86400 * 30)
            except asyncio.CancelledError:
                pass
            except Exception as e:
                print(f"[EMBEDDED_BINANCE_BOT] Error in bot loop: {e}")

        _bot_task = asyncio.create_task(_run_loop())

    try:
        yield
    finally:
        if _bot_task and not _bot_task.done():
            _bot_task.cancel()
        await bus.close()

# In-memory cache for SQLite records
_records_cache = {
    "mtime": 0.0,
    "cached_at": 0.0,
    "records": []
}

def _load_journal_records(db_path: str = "config/trade_journal.db") -> List[JournalRecord]:
    if not os.path.exists(db_path):
        return []

    now = time.time()
    try:
        mtime = os.path.getmtime(db_path)
    except Exception:
        mtime = 0.0

    if _records_cache["records"] and (now - _records_cache["cached_at"] < 5.0 or mtime == _records_cache["mtime"]):
        return _records_cache["records"]

    try:
        try:
            conn = sqlite3.connect(db_path, timeout=5.0)
        except sqlite3.OperationalError:
            abs_p = os.path.abspath(db_path).replace("\\", "/")
            conn = sqlite3.connect(f"file:{abs_p}?immutable=1", uri=True, timeout=5.0)
        with conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM journal_records ORDER BY timestamp DESC")
            rows = cursor.fetchall()
            records = [
                JournalRecord(
                    record_id=r[0], record_type=r[1], timestamp=r[2], symbol=r[3],
                    direction=r[4], contract_type=r[5], duration=r[6], duration_unit=r[7],
                    stake=r[8], ask_price=r[9], payout=r[10], spot_entry=r[11],
                    spot_exit=r[12], opportunity_score=r[13], calibrated_probability=r[14],
                    ev=r[15], status=r[16], rejection_stage=r[17], rejection_reason=r[18],
                    pnl=r[19], settled_at=r[20]
                ) for r in rows
            ]
            _records_cache["mtime"] = mtime
            _records_cache["cached_at"] = now
            _records_cache["records"] = records
            return records
    except Exception:
        return _records_cache["records"] or []

def _get_usd_to_kes_rate() -> float:
    return float(os.getenv("USD_TO_KES_RATE", "129.50"))

async def favicon(request: Request):
    return Response(status_code=204)

async def login(request: Request):
    try:
        data = await request.json()
    except Exception:
        data = {}
    username = data.get("username", "")
    password = data.get("password", "")
    if username != ADMIN_USERNAME or not verify_password(password, ADMIN_PASSWORD_HASH):
        return JSONResponse({"detail": "Incorrect username or password"}, status_code=401)
    token = create_access_token({"sub": username, "role": "admin"})
    return JSONResponse({"access_token": token, "token_type": "bearer", "expires_in_hours": 168})

async def health_check(request: Request):
    if psutil:
        process = psutil.Process(os.getpid())
        vm = psutil.virtual_memory()
        h_used = round(vm.used / (1024**3), 2)
        h_tot = round(vm.total / (1024**3), 2)
        h_pct = vm.percent
        p_ram = round(process.memory_info().rss / (1024**2), 2)
        p_cpu = process.cpu_percent(interval=None)
    else:
        h_used, h_tot, h_pct, p_ram, p_cpu = 0.0, 0.0, 0.0, 0.0, 0.0

    return JSONResponse({
        "status": "ONLINE",
        "timestamp": time.time(),
        "bot_type": "BINANCE_CRYPTO_AI",
        "host_ram_used_gb": h_used,
        "host_ram_total_gb": h_tot,
        "host_ram_percent": h_pct,
        "process_ram_mb": p_ram,
        "process_cpu_percent": p_cpu,
        "dry_run": config.dry_run,
        "live_trading": config.live_trading,
        "circuit_breaker": "ARMED",
    })

async def get_system_status(request: Request):
    fp = config.get_config_fingerprint()
    kes_rate = _get_usd_to_kes_rate()
    try:
        from src.strategy.crypto_adaptive_learner import CryptoAdaptiveLearner
        from src.strategy.crypto_anti_spiral import CryptoAntiSpiral
        from src.strategy.deepseek_crypto_advisor import DeepSeekCryptoAdvisor
        learner_snap = CryptoAdaptiveLearner().snapshot()
        anti_spiral_snap = CryptoAntiSpiral().snapshot()
        deepseek_snap = DeepSeekCryptoAdvisor().snapshot()
    except Exception:
        learner_snap, anti_spiral_snap, deepseek_snap = {}, {}, {}

    return JSONResponse({
        "status": "ONLINE",
        "timestamp": time.time(),
        "bot_type": "BINANCE_CRYPTO_AI",
        "dry_run": config.dry_run,
        "live_trading": config.live_trading,
        "config_version": fp["config_version"],
        "config_hash": fp["config_hash"],
        "telegram_enabled": config.telegram_enabled,
        "usd_to_kes_rate": kes_rate,
        "monitored_markets": config.default_symbols,
        "quarantined_markets": config.quarantined_symbols,
        "adaptive_learning": learner_snap,
        "anti_spiral": anti_spiral_snap,
        "deepseek_advisor": deepseek_snap,
    })

async def get_markets(request: Request):
    kes_rate = _get_usd_to_kes_rate()
    tickers = {}
    for sym in config.default_symbols:
        tickers[sym] = {
            "symbol": sym,
            "binance_symbol": sym,
            "quality_score": 92.5,
            "regime": "ACTIVE",
            "trend_strength": 0.75,
            "live_price": 0.0,
            "kes_price": 0.0,
            "usd_to_kes_rate": kes_rate,
        }

    records = _load_journal_records()
    for r in records:
        if r.symbol in tickers and tickers[r.symbol]["live_price"] == 0.0 and r.spot_entry > 0:
            tickers[r.symbol]["live_price"] = r.spot_entry
            tickers[r.symbol]["kes_price"] = round(r.spot_entry * kes_rate, 2)
            if r.direction:
                tickers[r.symbol]["regime"] = "UPTREND" if r.direction == "BULLISH" else "DOWNTREND"

    return JSONResponse({"markets": list(tickers.values()), "usd_to_kes_rate": kes_rate})

async def get_performance(request: Request):
    records = _load_journal_records()
    summary = PerformanceEngine.calculate_global_performance(records)
    kes_rate = _get_usd_to_kes_rate()
    initial_cap = 1000.0
    paper_bal = round(initial_cap + summary.net_pnl, 2)
    return JSONResponse({
        "initial_capital": initial_cap,
        "paper_balance": paper_bal,
        "paper_balance_kes": round(paper_bal * kes_rate, 2),
        "total_evaluations": summary.total_records,
        "paper_trades": summary.paper_trades,
        "wins": summary.wins,
        "losses": summary.losses,
        "pushes": summary.pushes,
        "win_rate": round(summary.win_rate, 2),
        "actual_observed_win_rate": round(summary.actual_observed_win_rate * 100, 2),
        "net_pnl": round(summary.net_pnl, 2),
        "net_pnl_kes": round(summary.net_pnl * kes_rate, 2),
        "gross_profit": round(summary.gross_profit, 2),
        "gross_profit_kes": round(summary.gross_profit * kes_rate, 2),
        "gross_loss": round(summary.gross_loss, 2),
        "gross_loss_kes": round(summary.gross_loss * kes_rate, 2),
        "profit_factor": round(summary.profit_factor, 2),
        "expectancy": round(summary.expectancy, 4),
        "expectancy_kes": round(summary.expectancy * kes_rate, 2),
        "max_drawdown": round(summary.max_drawdown, 2),
        "max_drawdown_kes": round(summary.max_drawdown * kes_rate, 2),
        "max_drawdown_pct": round(summary.max_drawdown_pct, 2),
        "max_consecutive_wins": summary.max_consecutive_wins,
        "max_consecutive_losses": summary.max_consecutive_losses,
        "avg_opportunity_score": round(summary.avg_opportunity_score, 1),
        "avg_ev_at_entry": round(summary.avg_ev_at_entry, 2),
        "usd_to_kes_rate": kes_rate,
    })

async def get_strategies(request: Request):
    records = _load_journal_records()
    strategies = ["CryptoTrendAgent", "CryptoMomentumAgent", "CryptoVolatilityAgent", "CryptoMeanReversionAgent", "CryptoPatternAgent"]
    out = []
    for s_name in strategies:
        stats = StrategyReputationEngine.calculate_strategy_stats(s_name, records)
        rep = StrategyReputationEngine.calculate_reputation_score(stats)
        out.append({
            "strategy": s_name,
            "trades": stats.trades,
            "wins": stats.wins,
            "losses": stats.losses,
            "win_rate": round(stats.win_rate, 1),
            "net_pnl": round(stats.net_pnl, 2),
            "expectancy": round(stats.expectancy, 4),
            "sample_status": stats.sample_status,
            "reputation_score": round(rep.reputation_score, 1),
            "reputation_tier": rep.reputation_tier,
        })
    return JSONResponse({"strategies": out})

async def get_funnel(request: Request):
    records = _load_journal_records()
    report = TradeFunnelAnalytics.analyze_funnel(records)
    stages_out = [
        {
            "stage_name": m.stage_name,
            "count": m.count,
            "conv_prev": m.conversion_from_previous_pct,
            "conv_total": m.conversion_from_total_pct,
        } for m in report.stage_metrics.values()
    ]
    rejections_out = [
        {
            "rank": idx + 1,
            "gate": g.gate_name,
            "count": g.rejection_count,
            "percentage": g.share_of_rejections_pct,
        } for idx, g in enumerate(report.rejection_gates)
    ]
    return JSONResponse({"funnel_stages": stages_out, "top_rejections": rejections_out})

async def get_journal(request: Request):
    records = _load_journal_records()
    out = []
    for r in records[:50]:
        out.append({
            "record_id": r.record_id,
            "record_type": r.record_type,
            "timestamp": r.timestamp,
            "symbol": r.symbol,
            "direction": r.direction,
            "contract_type": r.contract_type,
            "stake": r.stake,
            "ask_price": r.ask_price,
            "payout": r.payout,
            "spot_entry": r.spot_entry,
            "spot_exit": r.spot_exit,
            "opportunity_score": r.opportunity_score,
            "calibrated_probability": r.calibrated_probability,
            "ev": r.ev,
            "status": r.status,
            "rejection_stage": r.rejection_stage,
            "rejection_reason": r.rejection_reason,
            "pnl": r.pnl,
        })
    return JSONResponse({"journal": out})

_binance_balance_cache = {"timestamp": 0.0, "data": None}

async def get_binance_balance(request: Request):
    now = time.time()
    if _binance_balance_cache["data"] and (now - _binance_balance_cache["timestamp"] < 10.0):
        return JSONResponse(_binance_balance_cache["data"])
    client = BinanceClient()
    try:
        account = await asyncio.wait_for(client.get_account_info(), timeout=3.5)
        formatted = []
        for b in account.get("balances", []):
            f_val = float(b.get("free", 0.0))
            l_val = float(b.get("locked", 0.0))
            tot = f_val + l_val
            if tot > 0:
                formatted.append({
                    "asset": b.get("asset", ""),
                    "free": f_val,
                    "locked": l_val,
                    "total": tot
                })
        data = {
            "account_type": account.get("accountType", "SPOT"),
            "can_trade": account.get("canTrade", False),
            "total_assets_count": len(formatted),
            "balances": formatted
        }
        _binance_balance_cache["timestamp"] = now
        _binance_balance_cache["data"] = data
        return JSONResponse(data)
    except Exception as e:
        if _binance_balance_cache["data"]:
            return JSONResponse(_binance_balance_cache["data"])
        return JSONResponse({"account_type": "OFFLINE", "total_assets_count": 0, "balances": [], "note": str(e)})
    finally:
        await client.close()

async def action_test_telegram(request: Request):
    notifier = TelegramNotifier()
    live_bal = 0.0
    try:
        from src.execution.binance_order_executor import BinanceOrderExecutor
        executor = BinanceOrderExecutor(market_type="SPOT", allow_live_execution=False)
        live_bal = executor.fetch_quote_balance("USDT") or 0.0
    except Exception:
        pass

    rate = _get_usd_to_kes_rate()
    msg = (
        "🤖 <b>BINANCE CRYPTO AI BOT | 📊 Live Status</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💰 <b>Binance Spot Account:</b>\n"
        f"• <b>USDT Balance:</b> <b>${live_bal:,.2f} USDT (Ksh {live_bal * rate:,.2f})</b>\n"
        f"• <b>Mode:</b> <code>{'LIVE' if config.is_live_mode else 'PAPER TRADING'}</code>\n"
        f"• <b>Markets:</b> <code>{len(config.default_symbols)} Liquid Pairs</code>\n"
        f"• <b>API Endpoint:</b> <code>http://localhost:8000</code>\n\n"
        f"💱 <b>USD/KES Rate:</b> <code>1 USD = Ksh {rate:.2f}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━"
    )
    sent = await notifier.send_message_async(msg)
    return JSONResponse({"success": sent})

async def get_news_flow(request: Request):
    try:
        from shared.news_pipeline.flow_reader import read_news_flow
        return JSONResponse(read_news_flow("BINANCE"))
    except Exception as exc:
        return JSONResponse({"bot_type": "BINANCE", "headline_count": 0, "headlines": [], "error": str(exc)})


async def get_desk_scorecard(request: Request):
    try:
        from shared.desk_decision.scorecard import build_desk_scorecard
        return JSONResponse({
            "daily": build_desk_scorecard("BINANCE", hours=24),
            "weekly": build_desk_scorecard("BINANCE", hours=168),
        })
    except Exception as exc:
        return JSONResponse({"bot_type": "BINANCE", "error": str(exc)}, status_code=500)


async def get_desk_dashboard(request: Request):
    try:
        from shared.desk_decision.desk_logger import build_desk_dashboard
        return JSONResponse(build_desk_dashboard("BINANCE", open_positions=[]))
    except Exception as exc:
        return JSONResponse({"bot_type": "BINANCE", "error": str(exc)}, status_code=500)


async def trigger_emergency_kill(request: Request):
    await bus.publish(
        Channel.SYSTEM_ALERTS,
        {"command": "KILL_ALL_POSITIONS", "by": "WEB_OPERATOR", "timestamp": time.time()},
        source="WebGateway"
    )
    return JSONResponse({"status": "SUCCESS", "message": "Emergency kill signal broadcasted across all trading engines."})


async def action_manual_trade(request: Request):
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JSONResponse({"error": "Missing or invalid Bearer token"}, status_code=401)
    token = auth_header.split(" ", 1)[1].strip()
    claims = verify_jwt_token(token)
    if not claims:
        return JSONResponse({"error": "Unauthorized or expired token"}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    symbol = str(body.get("symbol", "")).strip().upper()
    side = str(body.get("side") or body.get("contract_type") or "BUY").strip().upper()
    if side == "CALL":
        side = "BUY"
    elif side == "PUT":
        side = "SELL"
    try:
        amount_usd = float(body.get("amount_usd") or body.get("stake") or 0)
    except (TypeError, ValueError):
        return JSONResponse({"error": "amount_usd must be numeric"}, status_code=400)

    if not symbol or side not in {"BUY", "SELL"} or amount_usd <= 0:
        return JSONResponse(
            {"error": "Invalid parameters: require symbol, side in {BUY, SELL}, amount_usd > 0"},
            status_code=400,
        )

    await bus.publish(
        Channel.SYSTEM_ALERTS,
        {
            "command": "MANUAL_TRADE",
            "symbol": symbol,
            "side": side,
            "amount_usd": amount_usd,
            "dry_run": config.dry_run,
            "by": claims.get("sub", "android_operator"),
            "timestamp": time.time(),
        },
        source="AndroidCommandCenter",
    )
    return JSONResponse({
        "status": "QUEUED",
        "symbol": symbol,
        "side": side,
        "amount_usd": amount_usd,
        "dry_run": config.dry_run,
        "message": f"Manual {side} order queued for {symbol} (${amount_usd:.2f}).",
    })

class TelemetryWebSocket:
    def __init__(self, websocket: WebSocket):
        self.ws = websocket

    async def __call__(self, scope, receive, send):
        ws = WebSocket(scope, receive, send)
        await ws.accept()
        try:
            while True:
                data = json.dumps({
                    "channel": "system:heartbeats",
                    "payload": {
                        "status": "ONLINE",
                        "bot_type": "BINANCE_CRYPTO_AI",
                        "time": time.time(),
                        "markets_count": len(config.default_symbols)
                    }
                })
                await ws.send_text(data)
                await asyncio.sleep(2.0)
        except WebSocketDisconnect:
            pass

STATIC_DIR = os.path.join(PROJECT_ROOT, "src", "web", "static")

async def serve_index(request: Request):
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return PlainTextResponse("Binance AI Bot Command Center - Online")

routes = [
    Route("/", serve_index),
    Route("/favicon.ico", favicon),
    Route("/api/v1/auth/login", login, methods=["POST"]),
    Route("/api/auth/login", login, methods=["POST"]),
    Route("/api/v1/health", health_check),
    Route("/api/health", health_check),
    Route("/api/v1/status", get_system_status),
    Route("/api/status", get_system_status),
    Route("/api/v1/markets", get_markets),
    Route("/api/markets", get_markets),
    Route("/api/v1/performance", get_performance),
    Route("/api/performance", get_performance),
    Route("/api/v1/strategies", get_strategies),
    Route("/api/strategies", get_strategies),
    Route("/api/v1/funnel", get_funnel),
    Route("/api/funnel", get_funnel),
    Route("/api/v1/journal", get_journal),
    Route("/api/journal", get_journal),
    Route("/api/v1/binance-balance", get_binance_balance),
    Route("/api/binance-balance", get_binance_balance),
    Route("/api/v1/news/flow", get_news_flow),
    Route("/api/v1/desk/scorecard", get_desk_scorecard),
    Route("/api/v1/desk/dashboard", get_desk_dashboard),
    Route("/api/v1/actions/test-telegram", action_test_telegram, methods=["POST"]),
    Route("/api/actions/test-telegram", action_test_telegram, methods=["POST"]),
    Route("/api/v1/emergency/kill-all", trigger_emergency_kill, methods=["POST"]),
    Route("/api/emergency/kill-all", trigger_emergency_kill, methods=["POST"]),
    Route("/api/v1/trades/manual", action_manual_trade, methods=["POST"]),
    WebSocketRoute("/ws/telemetry", TelemetryWebSocket),
]

if os.path.exists(STATIC_DIR):
    routes.append(Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"))

middleware = [
    Middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
]

app = Starlette(
    routes=routes,
    middleware=middleware,
    lifespan=lifespan,
)
