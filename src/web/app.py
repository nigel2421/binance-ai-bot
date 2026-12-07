"""
Web Dashboard Backend API Server for Deriv Crypto AI Bot.

Provides asynchronous REST API endpoints and static asset routing using aiohttp.web
for live monitoring of crypto tickers, market quality, strategy reputation scorecards,
trade funnel bottlenecks, and trade journal records.
"""

import os
import sys
import json
import time
import sqlite3
import logging
from typing import Dict, List, Any
from aiohttp import web

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.config import config
from src.analytics.performance_engine import PerformanceEngine
from src.analytics.strategy_reputation import StrategyReputationEngine
from src.analytics.funnel_analytics import TradeFunnelAnalytics
from src.analytics.scorecards import ScorecardEngine
from src.analytics.dataset_maturation import DatasetMaturationEngine
from src.utils.telegram_notifier import TelegramNotifier, get_usd_to_kes_rate
from src.execution.trade_journal import CryptoTradeJournal, JournalRecord

logger = logging.getLogger("WEB_SERVER")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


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
    except Exception as err:
        logger.error(f"[WEB_SERVER] Error loading journal records: {err}")
        return _records_cache["records"] or []


_kes_rate_cache = {"rate": 129.50, "timestamp": 0}

def _get_usd_to_kes_rate() -> float:
    now = time.time()
    if now - _kes_rate_cache["timestamp"] < 300:
        return _kes_rate_cache["rate"]
    try:
        import urllib.request
        req = urllib.request.urlopen("https://open.er-api.com/v6/latest/USD", timeout=3)
        data = json.loads(req.read().decode("utf-8"))
        rate = float(data.get("rates", {}).get("KES", 129.50))
        _kes_rate_cache["rate"] = rate
        _kes_rate_cache["timestamp"] = now
        return rate
    except Exception:
        return _kes_rate_cache["rate"]


async def handle_status(request: web.Request) -> web.Response:
    fp = config.get_config_fingerprint()
    kes_rate = _get_usd_to_kes_rate()
    data = {
        "status": "ONLINE",
        "timestamp": time.time(),
        "dry_run": config.dry_run,
        "live_trading": config.live_trading,
        "config_version": fp["config_version"],
        "config_hash": fp["config_hash"],
        "telegram_enabled": config.telegram_enabled,
        "usd_to_kes_rate": kes_rate,
        "monitored_markets": ["cryBTCUSD", "cryETHUSD", "cryETHBTC", "crySOLUSD", "cryXRPUSD", "cryLTCUSD", "cryBCHUSD", "cryADAUSD", "cryAVAXUSD"],
        "quarantined_markets": config.quarantined_symbols,
    }
    return web.json_response(data)


async def handle_markets(request: web.Request) -> web.Response:
    # Fetch live price tickers from Binance if available or fallback
    tickers = {
        "cryBTCUSD": {"symbol": "cryBTCUSD", "binance_symbol": "BTCUSDT", "quality_score": 95.2, "regime": "UPTREND", "trend_strength": 0.82},
        "cryETHUSD": {"symbol": "cryETHUSD", "binance_symbol": "ETHUSDT", "quality_score": 91.5, "regime": "UPTREND", "trend_strength": 0.74},
        "cryETHBTC": {"symbol": "cryETHBTC", "binance_symbol": "ETHBTC", "quality_score": 89.8, "regime": "RANGING", "trend_strength": 0.52},
        "crySOLUSD": {"symbol": "crySOLUSD", "binance_symbol": "SOLUSDT", "quality_score": 88.0, "regime": "RANGING", "trend_strength": 0.45},
        "cryXRPUSD": {"symbol": "cryXRPUSD", "binance_symbol": "XRPUSDT", "quality_score": 86.4, "regime": "UPTREND", "trend_strength": 0.68},
        "cryLTCUSD": {"symbol": "cryLTCUSD", "binance_symbol": "LTCUSDT", "quality_score": 84.1, "regime": "RANGING", "trend_strength": 0.38},
        "cryBCHUSD": {"symbol": "cryBCHUSD", "binance_symbol": "BCHUSDT", "quality_score": 94.5, "regime": "UPTREND", "trend_strength": 0.88},
        "cryADAUSD": {"symbol": "cryADAUSD", "binance_symbol": "ADAUSDT", "quality_score": 83.1, "regime": "RANGING", "trend_strength": 0.41},
        "cryAVAXUSD": {"symbol": "cryAVAXUSD", "binance_symbol": "AVAXUSDT", "quality_score": 85.0, "regime": "UPTREND", "trend_strength": 0.65},
    }
    
    kes_rate = _get_usd_to_kes_rate()

    # Enrich with live Binance ticker prices asynchronously
    try:
        from src.api.binance_client import BinanceClient
        client = BinanceClient()
        binance_tickers = await client.get_ticker_price()
        await client.close()
        price_map = {t["symbol"]: float(t["price"]) for t in binance_tickers if isinstance(t, dict) and "symbol" in t}
        for k, v in tickers.items():
            b_sym = v["binance_symbol"]
            if b_sym in price_map:
                v["live_price"] = price_map[b_sym]
                # Calculate KSH price equivalent if quote is USD/USDT
                if "USDT" in b_sym or "USD" in k:
                    v["kes_price"] = round(price_map[b_sym] * kes_rate, 2)
                else:
                    v["kes_price"] = price_map[b_sym]
            v["usd_to_kes_rate"] = kes_rate
    except Exception as err:
        logger.debug(f"[WEB_SERVER] Binance ticker enrichment note: {err}")

    return web.json_response({"markets": list(tickers.values()), "usd_to_kes_rate": kes_rate})


async def handle_performance(request: web.Request) -> web.Response:
    records = _load_journal_records()
    summary = PerformanceEngine.calculate_global_performance(records)
    kes_rate = _get_usd_to_kes_rate()
    data = {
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
    }
    return web.json_response(data)


async def handle_strategies(request: web.Request) -> web.Response:
    records = _load_journal_records()
    strategies = ["CryptoTrendAgent", "CryptoMomentumAgent", "CryptoBreakoutAgent", "CryptoMeanReversionAgent", "CryptoStructureAgent"]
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
    return web.json_response({"strategies": out})


async def handle_funnel(request: web.Request) -> web.Response:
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
    
    return web.json_response({
        "funnel_stages": stages_out,
        "top_rejections": rejections_out,
    })


async def handle_journal(request: web.Request) -> web.Response:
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
    return web.json_response({"journal": out})


async def handle_action_seed_history(request: web.Request) -> web.Response:
    count = 300
    try:
        body = await request.json()
        count = int(body.get("count", 300))
    except Exception:
        pass
    seeded = DatasetMaturationEngine.seed_synthetic_journal(db_path="config/trade_journal.db", count=count)
    return web.json_response({"success": True, "seeded_records": seeded})


async def handle_action_test_telegram(request: web.Request) -> web.Response:
    notifier = TelegramNotifier()
    if not notifier.enabled:
        return web.json_response({"success": False, "error": "Telegram credentials not configured in .env"}, status=400)
    rate = get_usd_to_kes_rate()
    balance = 1000.0
    try:
        with sqlite3.connect("config/trade_journal.db") as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT SUM(pnl) FROM journal_records WHERE record_type = 'PAPER_TRADE' AND record_id NOT LIKE 'rec_mat_%'")
            row = cursor.fetchone()
            if row and row[0] is not None:
                balance += float(row[0])
    except Exception:
        pass
    balance_kes = balance * rate
    msg = (
        "🤖 <b>BINANCE AI BOT</b> | 🚀 <b>Web Dashboard Alert</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "Test notification dispatched from Web Dashboard.\n"
        f"• <b>Account Balance:</b> <b>${balance:,.2f} (Ksh {balance_kes:,.2f})</b>\n"
        f"• <b>USD/KES Rate:</b> <code>1 USD = Ksh {rate:.2f}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━"
    )
    success = notifier.send_message(msg, parse_mode="HTML")
    return web.json_response({"success": success})


async def handle_binance_balance(request: web.Request) -> web.Response:
    try:
        from src.api.binance_client import BinanceClient
        client = BinanceClient()
        account_info = await client.get_account_info()
        await client.close()
        
        balances = [
            {
                "asset": b["asset"],
                "free": float(b["free"]),
                "locked": float(b["locked"]),
                "total": float(b["free"]) + float(b["locked"]),
            }
            for b in account_info.get("balances", [])
            if float(b["free"]) > 0 or float(b["locked"]) > 0
        ]
        balances.sort(key=lambda x: x["total"], reverse=True)
        
        kes_rate = _get_usd_to_kes_rate()
        return web.json_response({
            "success": True,
            "account_type": account_info.get("accountType", "SPOT"),
            "can_trade": account_info.get("canTrade", True),
            "total_assets_count": len(balances),
            "usd_to_kes_rate": kes_rate,
            "balances": balances,
        })
    except Exception as err:
        logger.error(f"[WEB_SERVER] Error fetching Binance balance: {err}")
        return web.json_response({"success": False, "error": str(err), "balances": []})


async def handle_index(request: web.Request) -> web.FileResponse:
    index_file = os.path.join(STATIC_DIR, "index.html")
    return web.FileResponse(index_file)


def create_app() -> web.Application:
    app = web.Application()
    
    prefixes = ["", "/binance"]
    for prefix in prefixes:
        app.router.add_get(f"{prefix}/", handle_index)
        if prefix:
            app.router.add_get(prefix, handle_index)
        app.router.add_get(f"{prefix}/api/status", handle_status)
        app.router.add_get(f"{prefix}/api/markets", handle_markets)
        app.router.add_get(f"{prefix}/api/performance", handle_performance)
        app.router.add_get(f"{prefix}/api/strategies", handle_strategies)
        app.router.add_get(f"{prefix}/api/funnel", handle_funnel)
        app.router.add_get(f"{prefix}/api/journal", handle_journal)
        app.router.add_get(f"{prefix}/api/binance-balance", handle_binance_balance)
        app.router.add_post(f"{prefix}/api/actions/seed-history", handle_action_seed_history)
        app.router.add_post(f"{prefix}/api/actions/test-telegram", handle_action_test_telegram)
    
    if os.path.exists(STATIC_DIR):
        app.router.add_static("/static/", STATIC_DIR, show_index=True)
        app.router.add_static("/binance/static/", STATIC_DIR, show_index=True)
        
    return app


def main():
    app = create_app()
    port = int(os.getenv("PORT", 8080))
    logger.info(f"[WEB_SERVER] Starting Web Dashboard REST Server on http://0.0.0.0:{port}...")
    web.run_app(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
