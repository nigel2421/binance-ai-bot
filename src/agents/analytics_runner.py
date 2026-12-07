"""
Analytics, Learning & Notification Service Runner.
Monitors executed and settled trades, calculates strategy reputation scores,
adjusts reinforcement weights, and dispatches Telegram alerts.
"""

import os
import sys
import time
import asyncio
import logging
from typing import Dict, Any, List, Optional
try:
    import psutil
except ImportError:
    psutil = None

# Add project root to sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.config import config
from src.common.bus import MessageBus, Channel
from src.analytics.strategy_reputation import StrategyReputationEngine
from src.analytics.performance_engine import PerformanceEngine
from src.execution.trade_journal import CryptoTradeJournal
from src.utils.telegram_notifier import TelegramNotifier, get_usd_to_kes_rate

logging.basicConfig(
    level=getattr(logging, config.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] [ANALYTICS] %(name)s: %(message)s"
)
logger = logging.getLogger("AnalyticsLearning")


class AnalyticsLearningService:
    def __init__(self):
        self.bus = MessageBus()
        self.notifier = TelegramNotifier()
        db_path = os.path.join(PROJECT_ROOT, "config", "trade_journal.db")
        self.trade_journal = CryptoTradeJournal(db_path)
        self.strategy_weights = {
            "CryptoTrendAgent": 1.15,
            "CryptoBreakoutAgent": 1.20,
            "CryptoMomentumAgent": 1.05,
            "CryptoMeanReversionAgent": 0.95,
            "CryptoStructureAgent": 1.00
        }
        self.trades_history = []
        self._running = False
        self.initial_balance = 1000.0
        self.current_balance = 1000.0
        self._init_balance()

        # 20-Minute Periodic Summary Configuration & Metrics
        self.summary_interval_sec = 20 * 60  # 20 minutes (1200 seconds)
        self.window_start_time = time.time()
        self.window_start_balance = self.get_current_balance()
        self.window_trades_count = 0
        self.window_wins = 0
        self.window_losses = 0
        self.window_pnl = 0.0

        # Venue-specific metrics (Deriv & Binance)
        self.window_deriv_trades_count = 0
        self.window_deriv_wins = 0
        self.window_deriv_losses = 0
        self.window_deriv_pnl = 0.0
        self.window_deriv_symbols: set = set()

        self.window_binance_trades_count = 0
        self.window_binance_wins = 0
        self.window_binance_losses = 0
        self.window_binance_pnl = 0.0
        self.window_binance_symbols: set = set()

        # All-time session tracking by venue
        self.all_time_deriv_wins = 0
        self.all_time_deriv_losses = 0
        self.all_time_binance_wins = 0
        self.all_time_binance_losses = 0

        # General tracking
        self.all_time_wins = 0
        self.all_time_losses = 0
        self.symbol_stats: Dict[str, Dict[str, int]] = {}
        self._init_all_time_stats()
        self._summary_task = None

    def _init_balance(self):
        try:
            summary = self.trade_journal.get_summary()
            total_pnl = float(summary.get("real_paper_pnl", 0.0))
            self.current_balance = round(self.initial_balance + total_pnl, 2)
        except Exception:
            self.current_balance = self.initial_balance

    def _init_all_time_stats(self):
        try:
            summary = self.trade_journal.get_summary()
            status_counts = summary.get("status_counts", {})
            self.all_time_wins = int(status_counts.get("WON", 0))
            self.all_time_losses = int(status_counts.get("LOST", 0))

            with self.trade_journal._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT 
                        CASE WHEN symbol LIKE 'cry%' THEN 'DERIV' ELSE 'BINANCE' END as venue,
                        status,
                        COUNT(*)
                    FROM journal_records
                    WHERE record_type = 'PAPER_TRADE' AND status IN ('WON', 'LOST')
                    GROUP BY venue, status
                """)
                for row in cursor.fetchall():
                    venue, status, count = row[0], row[1], int(row[2])
                    if venue == 'DERIV':
                        if status == 'WON':
                            self.all_time_deriv_wins = count
                        elif status == 'LOST':
                            self.all_time_deriv_losses = count
                    else:
                        if status == 'WON':
                            self.all_time_binance_wins = count
                        elif status == 'LOST':
                            self.all_time_binance_losses = count

                # Load per-symbol historical win/loss statistics to prevent cold-start death spiral
                cursor.execute("""
                    SELECT symbol, status, COUNT(*)
                    FROM journal_records
                    WHERE record_type = 'PAPER_TRADE' AND status IN ('WON', 'LOST') AND symbol != ''
                    GROUP BY symbol, status
                """)
                for row in cursor.fetchall():
                    s_sym, s_st, s_cnt = str(row[0]), str(row[1]), int(row[2])
                    if s_sym not in self.symbol_stats:
                        self.symbol_stats[s_sym] = {"wins": 0, "losses": 0}
                    if s_st == 'WON':
                        self.symbol_stats[s_sym]["wins"] = s_cnt
                    elif s_st == 'LOST':
                        self.symbol_stats[s_sym]["losses"] = s_cnt
                logger.info(f"[HISTORICAL STATS] Loaded empirical win/loss data for {len(self.symbol_stats)} symbols from journal.")
        except Exception as e:
            logger.debug(f"Could not load historical trade counts: {e}")

    def get_current_balance(self) -> float:
        return round(self.current_balance, 2)

    async def initialize(self):
        logger.info("Initializing Analytics & Learning Engine...")
        await self.bus.connect()

        # Subscribe to execution and closed trades
        await self.bus.subscribe(Channel.ORDERS_EXECUTED, self.handle_order_executed)
        await self.bus.subscribe(Channel.ORDERS_CLOSED, self.handle_order_closed)
        await self.bus.subscribe(Channel.SYSTEM_ALERTS, self.handle_system_alert)
        logger.info("Subscribed to trade channels and alerts.")

        # Broadcast initial historical strategy reputation & symbol alpha across Redis
        prior_mean = 0.55
        prior_weight = 10.0
        init_win_rates = {
            s_sym: round(
                (s_dat["wins"] + prior_weight * prior_mean)
                / (s_dat["wins"] + s_dat["losses"] + prior_weight),
                3,
            )
            for s_sym, s_dat in self.symbol_stats.items()
            if (s_dat["wins"] + s_dat["losses"]) > 0
        }
        reputation_payload = {
            "strategy_weights": self.strategy_weights,
            "symbol_win_rates": init_win_rates,
            "total_settled_trades": self.all_time_wins + self.all_time_losses,
            "timestamp": time.time(),
        }
        await self.bus.publish(Channel.STRATEGY_REPUTATION, reputation_payload, source="AnalyticsLearning")
        logger.info(f"[BOOT LEARNING] Broadcasted initial historical win rates across {len(init_win_rates)} symbols to unblock EV gates.")

    async def handle_order_executed(self, order: dict):
        stake = float(order.get("stake", 10.0))
        if "balance" in order and order["balance"] is not None:
            self.current_balance = float(order["balance"])
        
        symbol = str(order.get("symbol", ""))
        exchange = str(order.get("exchange", "DERIV")).upper()
        is_deriv = (exchange == "DERIV" or symbol.startswith("cry"))

        self.window_trades_count += 1
        if is_deriv:
            self.window_deriv_trades_count += 1
            if symbol:
                self.window_deriv_symbols.add(symbol)
        else:
            self.window_binance_trades_count += 1
            if symbol:
                self.window_binance_symbols.add(symbol)

        logger.info(
            f"[ANALYTICS] New order opened: {symbol} {order.get('side')} on {exchange} "
            f"(Stake: ${stake:.2f}, Balance: ${self.current_balance:.2f}, Deriv Trades: {self.window_deriv_trades_count}, Binance Trades: {self.window_binance_trades_count})"
        )

    async def handle_order_closed(self, trade: dict):
        pnl = float(trade.get("pnl", 0.0))
        symbol = str(trade.get("symbol", ""))
        exchange = str(trade.get("exchange", "DERIV")).upper()
        is_deriv = (exchange == "DERIV" or symbol.startswith("cry"))
        status = trade.get("status", "WON" if pnl > 0 else "LOST")
        strategies = trade.get("strategies", ["CryptoTrendAgent"])
        self.trades_history.append(trade)

        if "balance" in trade and trade["balance"] is not None:
            self.current_balance = float(trade["balance"])
        else:
            self.current_balance = round(self.current_balance + pnl, 2)

        is_win = (status == "WON" or pnl > 0)

        # Track total window metrics
        if is_win:
            self.window_wins += 1
            self.all_time_wins += 1
        else:
            self.window_losses += 1
            self.all_time_losses += 1
        self.window_pnl = round(self.window_pnl + pnl, 2)

        # Track venue-specific metrics
        if is_deriv:
            if is_win:
                self.window_deriv_wins += 1
                self.all_time_deriv_wins += 1
            else:
                self.window_deriv_losses += 1
                self.all_time_deriv_losses += 1
            self.window_deriv_pnl = round(self.window_deriv_pnl + pnl, 2)
            if symbol:
                self.window_deriv_symbols.add(symbol)
        else:
            if is_win:
                self.window_binance_wins += 1
                self.all_time_binance_wins += 1
            else:
                self.window_binance_losses += 1
                self.all_time_binance_losses += 1
            self.window_binance_pnl = round(self.window_binance_pnl + pnl, 2)
            if symbol:
                self.window_binance_symbols.add(symbol)

        logger.info(
            f"[LEARNING ENGINE] Trade settled: {symbol} on {exchange} -> {status} "
            f"(PnL: ${pnl:+.2f}, New Balance: ${self.current_balance:.2f}). Updating strategy weights..."
        )

        # Reinforcement learning weight adjustment
        for strat in strategies:
            current_weight = self.strategy_weights.get(strat, 1.0)
            if is_win:
                # Reward winning strategy
                new_weight = round(min(current_weight + 0.02, 1.50), 3)
            else:
                # Penalize losing strategy
                new_weight = round(max(current_weight - 0.03, 0.50), 3)
            self.strategy_weights[strat] = new_weight
            logger.info(f"[WEIGHT UPDATE] {strat}: {current_weight} -> {new_weight}")

        # Track per-symbol win rates for closed-loop learning
        if symbol:
            if symbol not in self.symbol_stats:
                self.symbol_stats[symbol] = {"wins": 0, "losses": 0}
            if is_win:
                self.symbol_stats[symbol]["wins"] += 1
            else:
                self.symbol_stats[symbol]["losses"] += 1

        # Bayesian shrinkage prior (prior=0.55, weight=10) to prevent single-loss death spiral lockout
        prior_mean = 0.55
        prior_weight = 10.0
        symbol_win_rates = {
            s_sym: round(
                (s_dat["wins"] + prior_weight * prior_mean)
                / (s_dat["wins"] + s_dat["losses"] + prior_weight),
                3,
            )
            for s_sym, s_dat in self.symbol_stats.items()
            if (s_dat["wins"] + s_dat["losses"]) > 0
        }

        # Broadcast updated strategy reputation & symbol empirical alpha across Redis
        reputation_payload = {
            "strategy_weights": self.strategy_weights,
            "symbol_win_rates": symbol_win_rates,
            "total_settled_trades": len(self.trades_history),
            "last_trade_pnl": pnl,
            "timestamp": time.time()
        }
        await self.bus.publish(Channel.STRATEGY_REPUTATION, reputation_payload, source="AnalyticsLearning")

    async def send_periodic_summary(self):
        now_balance = self.get_current_balance()
        start_balance = self.window_start_balance

        logger.info(
            f"[TELEGRAM SUMMARY] Dispatching 20-min summaries: "
            f"DERIV: {self.window_deriv_trades_count} trades ({self.window_deriv_wins}W / {self.window_deriv_losses}L, PnL: ${self.window_deriv_pnl:+.2f}) | "
            f"BINANCE: {self.window_binance_trades_count} trades ({self.window_binance_wins}W / {self.window_binance_losses}L, PnL: ${self.window_binance_pnl:+.2f})"
        )

        if config.telegram_enabled:
            self.notifier.reset_cooldown()

            # 1. Dispatch DERIV 20-Minute Trading Summary
            deriv_msg = self.notifier.build_periodic_summary_text(
                interval_minutes=20,
                trades_count=self.window_deriv_trades_count,
                wins=self.window_deriv_wins,
                losses=self.window_deriv_losses,
                balance_before=start_balance,
                balance_after=now_balance,
                net_pnl=self.window_deriv_pnl,
                all_time_trades=self.all_time_deriv_wins + self.all_time_deriv_losses,
                all_time_wins=self.all_time_deriv_wins,
                all_time_losses=self.all_time_deriv_losses,
                venue="DERIV",
                active_symbols=list(self.window_deriv_symbols)
            )
            try:
                sent_deriv = await self.notifier.send_message_async(deriv_msg, parse_mode="HTML")
                if sent_deriv:
                    logger.info("[TELEGRAM SUMMARY] DERIV 20-minute summary dispatched successfully to Telegram.")
                else:
                    logger.warning("[TELEGRAM SUMMARY] DERIV summary dispatch returned False.")
            except Exception as e:
                logger.error(f"[TELEGRAM SUMMARY] Error dispatching DERIV summary: {e}")

            # Brief pause to respect Telegram message spacing
            await asyncio.sleep(2.5)

            # 2. Dispatch BINANCE 20-Minute Trading Summary
            binance_msg = self.notifier.build_periodic_summary_text(
                interval_minutes=20,
                trades_count=self.window_binance_trades_count,
                wins=self.window_binance_wins,
                losses=self.window_binance_losses,
                balance_before=start_balance,
                balance_after=now_balance,
                net_pnl=self.window_binance_pnl,
                all_time_trades=self.all_time_binance_wins + self.all_time_binance_losses,
                all_time_wins=self.all_time_binance_wins,
                all_time_losses=self.all_time_binance_losses,
                venue="BINANCE",
                active_symbols=list(self.window_binance_symbols)
            )
            try:
                sent_binance = await self.notifier.send_message_async(binance_msg, parse_mode="HTML")
                if sent_binance:
                    logger.info("[TELEGRAM SUMMARY] BINANCE 20-minute summary dispatched successfully to Telegram.")
                else:
                    logger.warning("[TELEGRAM SUMMARY] BINANCE summary dispatch returned False.")
            except Exception as e:
                logger.error(f"[TELEGRAM SUMMARY] Error dispatching BINANCE summary: {e}")

        # Roll the window over to the next 20 minutes
        self.window_start_time = time.time()
        self.window_start_balance = now_balance
        self.window_trades_count = 0
        self.window_wins = 0
        self.window_losses = 0
        self.window_pnl = 0.0
        self.window_deriv_trades_count = 0
        self.window_deriv_wins = 0
        self.window_deriv_losses = 0
        self.window_deriv_pnl = 0.0
        self.window_deriv_symbols.clear()
        self.window_binance_trades_count = 0
        self.window_binance_wins = 0
        self.window_binance_losses = 0
        self.window_binance_pnl = 0.0
        self.window_binance_symbols.clear()

    async def periodic_summary_loop(self):
        logger.info("Periodic Telegram 20-minute summary loop initiated.")
        # Send an initial summary after 15 seconds so the user can verify immediately
        try:
            await asyncio.sleep(15.0)
            if self._running:
                await self.send_periodic_summary()
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.error(f"Error in initial summary dispatch: {e}")

        while self._running:
            try:
                await asyncio.sleep(self.summary_interval_sec)
                if self._running:
                    await self.send_periodic_summary()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in periodic summary loop: {e}")
                await asyncio.sleep(10.0)

    async def handle_system_alert(self, alert: dict):
        if config.telegram_enabled:
            msg = (
                f"🤖 <b>BINANCE AI BOT</b> | ⚠️ <b>SYSTEM ALERT</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{alert}"
            )
            try:
                await self.notifier.send_message_async(msg)
            except Exception as e:
                logger.debug(f"Telegram alert error: {e}")

    async def send_heartbeat(self):
        if psutil:
            process = psutil.Process(os.getpid())
            ram_mb = round(process.memory_info().rss / (1024 * 1024), 2)
            cpu_pct = round(process.cpu_percent(interval=None), 1)
        else:
            ram_mb = 0.0
            cpu_pct = 0.0

        payload = {
            "agent": "AnalyticsLearning",
            "status": "HEALTHY",
            "tracked_trades": len(self.trades_history),
            "strategy_weights": self.strategy_weights,
            "ram_mb": round(ram_mb, 2),
            "cpu_pct": round(cpu_pct, 1),
            "timestamp": time.time()
        }
        await self.bus.publish(Channel.SYSTEM_HEARTBEATS, payload, source="AnalyticsLearning")

    async def start(self):
        await self.initialize()
        self._running = True
        logger.info("Analytics & Learning Engine active.")

        # Start the 20-minute periodic summary background task
        self._summary_task = asyncio.create_task(self.periodic_summary_loop())

        heartbeat_counter = 0
        while self._running:
            try:
                heartbeat_counter += 1
                if heartbeat_counter >= 10:
                    await self.send_heartbeat()
                    heartbeat_counter = 0
                await asyncio.sleep(2.0)
            except Exception as e:
                logger.error(f"Error in analytics loop: {e}")
                await asyncio.sleep(3.0)

    async def stop(self):
        self._running = False
        if self._summary_task:
            self._summary_task.cancel()
        await self.bus.close()
        logger.info("Analytics & Learning Engine stopped.")


if __name__ == "__main__":
    service = AnalyticsLearningService()
    try:
        asyncio.run(service.start())
    except (KeyboardInterrupt, SystemExit):
        asyncio.run(service.stop())
