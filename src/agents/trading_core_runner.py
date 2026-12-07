"""
Trading Core Runner: Market Scanner + Multi-Strategy Engine + Consensus Scorer.
Runs 24/7 as Container 2 (or standalone process).
Preloads and monitors both Deriv and Binance cryptocurrency markets.
"""

import os
import sys
import time
import asyncio
import logging
import psutil
from typing import List, Dict, Any

# Add project root to sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.config import config
from src.common.bus import MessageBus, Channel
from src.market.market_data_engine import CryptoMarketDataEngine
from src.market.crypto_market_registry import CryptoMarketRegistry, KNOWN_CRYPTO_CANDIDATES
from src.features.crypto_feature_engine import CryptoFeatureEngine
from src.features.market_structure import MarketStructureEngine
from src.agents.crypto_regime_agent import CryptoRegimeAgent, MultiTimeframeRegimeEngine, CryptoMarketQualityEngine
from src.strategy.strategy_team import CryptoStrategyTeam
from src.consensus.crypto_consensus_engine import CryptoConsensusEngine, ConsensusDirection
from src.consensus.signal_evidence_framework import compute_evidence_consensus, EvidenceWeightedConsensus
from src.opportunity.crypto_opportunity_scorer import CryptoOpportunityScorer
from src.api.binance_client import BinanceClient
from src.api.deriv_client import DerivClient

logging.basicConfig(
    level=getattr(logging, config.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] [TRADING_CORE] %(name)s: %(message)s"
)
logger = logging.getLogger("TradingCore")

BINANCE_MARKETS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


class TradingCoreService:
    def __init__(self):
        self.bus = MessageBus()
        self.binance_client = BinanceClient()
        self.deriv_client = DerivClient()
        self.registry = CryptoMarketRegistry(client=self.deriv_client)
        self.data_engine = CryptoMarketDataEngine(client=self.deriv_client)
        self.regime_agent = CryptoRegimeAgent()
        self.strategy_team = CryptoStrategyTeam()
        self.consensus_engine = CryptoConsensusEngine()
        self.opportunity_scorer = CryptoOpportunityScorer()
        self.active_symbols: List[str] = []
        self._running = False
        self._last_preload = 0
        self._scan_counter = 0

    async def initialize(self):
        logger.info("Initializing Trading Core Engine...")
        await self.bus.connect()

        # 1. Connect to Deriv to discover symbols
        try:
            connected = await self.deriv_client.connect()
            if connected:
                logger.info("Connected to Deriv WebSocket for market discovery.")
                deriv_syms = await self.registry.discover_markets()
                if deriv_syms:
                    self.active_symbols.extend(deriv_syms[:config.max_markets_to_watch])
        except Exception as e:
            logger.warning(f"Deriv connection/discovery notice: {e}")

        if not self.active_symbols:
            self.active_symbols = [
                s[0] for s in KNOWN_CRYPTO_CANDIDATES if s[0] not in config.quarantined_symbols
            ][:config.max_markets_to_watch]

        # 2. Add top Binance USDT pairs for dual-exchange coverage
        for b_sym in BINANCE_MARKETS:
            if b_sym not in self.active_symbols:
                self.active_symbols.append(b_sym)

        logger.info(f"Loaded {len(self.active_symbols)} active symbols into monitoring queue: {self.active_symbols}")

        # 3. Preload historical candles to warm up technical indicator buffers
        await self.preload_market_data()

    async def preload_market_data(self):
        deriv_syms = [s for s in self.active_symbols if not s.endswith("USDT")]
        binance_syms = [s for s in self.active_symbols if s.endswith("USDT")]

        logger.info(f"[TRADING_CORE] Preloading historical candles (Deriv: {len(deriv_syms)}, Binance: {len(binance_syms)})...")
        try:
            if deriv_syms:
                await self.data_engine.preload_historical_candles(
                    deriv_syms,
                    timeframes=["1m", "5m", "15m", "30m", "1h", "4h"],
                    count=100
                )
            if binance_syms:
                await self.data_engine.preload_binance_candles(
                    self.binance_client,
                    binance_syms,
                    timeframes=["1m", "5m", "15m", "30m", "1h", "4h"],
                    limit=100
                )
            self._last_preload = time.time()
            logger.info("[TRADING_CORE] Historical candle preload complete across all venues. Buffers warmed up.")
        except Exception as e:
            logger.warning(f"[TRADING_CORE] Error preloading candles: {e}", exc_info=True)

    async def send_heartbeat(self):
        process = psutil.Process(os.getpid())
        ram_mb = process.memory_info().rss / (1024 * 1024)
        cpu_pct = process.cpu_percent(interval=None)

        payload = {
            "agent": "TradingCore",
            "status": "HEALTHY",
            "monitored_markets": len(self.active_symbols),
            "ram_mb": round(ram_mb, 2),
            "cpu_pct": round(cpu_pct, 1),
            "timestamp": time.time()
        }
        await self.bus.publish(Channel.SYSTEM_HEARTBEATS, payload, source="TradingCore")

    def _load_platform_quarantine(self) -> set:
        import json
        from pathlib import Path
        for snap_path in (
            Path("/app/shared_signals/sentiment_snapshot.json"),
            Path("shared_signals/sentiment_snapshot.json"),
        ):
            if snap_path.exists():
                try:
                    data = json.loads(snap_path.read_text(encoding="utf-8"))
                    q_list = (data.get("platform_quarantine") or {}).get("BINANCE") or []
                    return {str(x).upper() for x in q_list if x}
                except Exception:
                    pass
                break
        return set()

    async def run_scan_cycle(self):
        self._scan_counter += 1
        now = time.time()

        # Refresh candle buffers periodically every 5 minutes
        if now - self._last_preload > 300:
            await self.preload_market_data()

        quarantined = self._load_platform_quarantine()
        for sym in self.active_symbols:
            if sym.upper() in quarantined:
                if self._scan_counter % 20 == 1:
                    logger.warning(f"[PLATFORM QUARANTINE] Skipping delisted/halted symbol {sym}")
                continue
            exchange = "BINANCE" if sym.endswith("USDT") else "DERIV"
            try:
                # 1. Collect multi-timeframe regime results across all available timeframes
                tf_results = {}
                for tf in self.data_engine.TIMEFRAMES_SEC:
                    df = self.data_engine.get_dataframe(sym, tf)
                    if df.empty or len(df) < 10:
                        continue
                    feat = CryptoFeatureEngine.calculate_snapshot(df, sym, tf)
                    struct = MarketStructureEngine.analyze_structure(df, sym, tf)
                    res = self.regime_agent.classify_regime(feat, struct)
                    tf_results[tf] = res

                if not tf_results or "15m" not in tf_results:
                    continue

                mtf_res = MultiTimeframeRegimeEngine.evaluate_multitimeframe_regime(sym, tf_results)

                # 2. Gather higher timeframe feature snapshots for strategy specialists
                df_15m = self.data_engine.get_dataframe(sym, "15m")
                df_1h = self.data_engine.get_dataframe(sym, "1h")
                df_4h = self.data_engine.get_dataframe(sym, "4h")

                p_feat = CryptoFeatureEngine.calculate_snapshot(df_15m, sym, "15m")
                struct_dict = MarketStructureEngine.analyze_structure(df_15m, sym, "15m").to_dict()

                tf_snapshots = {}
                for tf_name, df_tf in [("15m", df_15m), ("1h", df_1h), ("4h", df_4h)]:
                    if not df_tf.empty and len(df_tf) >= 10:
                        snap = CryptoFeatureEngine.calculate_snapshot(df_tf, sym, tf_name)
                        tf_snapshots[tf_name] = snap.to_dict()
                    elif not df_15m.empty:
                        snap = CryptoFeatureEngine.calculate_snapshot(df_15m, sym, tf_name)
                        tf_snapshots[tf_name] = snap.to_dict()

                # Calculate Market Quality Score
                r15m = tf_results.get("15m")
                trend_str = getattr(r15m.trend, "strength", 0.5) if r15m else 0.5
                quality_score = CryptoMarketQualityEngine.calculate_quality_score(
                    p_feat.data_quality_score,
                    mtf_res.get("regime_confidence", 0.70),
                    mtf_res.get("timeframe_alignment", 75.0),
                    trend_str
                )
                mtf_res["market_quality"] = quality_score
                mtf_res["confidence"] = mtf_res.get("regime_confidence", 0.70)
                mtf_res["alignment"] = mtf_res.get("timeframe_alignment", 75.0)

                # 3. Stream Health & Staleness Gate
                watcher_health = self.data_engine.get_stream_health(sym)
                if not watcher_health.get("is_healthy", False):
                    if self._scan_counter % 20 == 1:
                        logger.warning(
                            f"[STALE DATA GATE] Skipping {sym}: Feed is {watcher_health.get('state')} "
                            f"(Last update: {watcher_health.get('seconds_since_last_tick', 0)}s ago)"
                        )
                    continue

                # 4. Evaluate Strategy Specialists
                signals = self.strategy_team.evaluate_market(
                    symbol=sym,
                    feature_snapshots=tf_snapshots,
                    regime_snapshot=mtf_res,
                    structure_snapshot=struct_dict,
                    watcher_health=watcher_health,
                    allow_offline=True
                )

                # 5. Evaluate Multi-Family Evidence Weighted Consensus
                evidence = compute_evidence_consensus(
                    symbol=sym,
                    signals=signals,
                    agent_weights=self.consensus_engine.strategy_weights
                )

                # Collect candidate names for logging
                candidates = [s for s in signals if s.status.value == "CANDIDATE"]
                candidate_names = [f"{s.strategy}:{s.direction.value}" for s in candidates]

                # Log scan update periodically or when candidates exist
                if self._scan_counter % 5 == 1 or candidates:
                    logger.info(
                        f"[SCAN] {sym} ({exchange}) | Regime: {mtf_res.get('overall_regime')} | "
                        f"Evidence: {evidence.direction} (Conf: {evidence.confidence:.2f}, Div: {evidence.diversity_score:.2f}) | "
                        f"Candidates: {candidate_names or 'None'}"
                    )

                # 6. Actionable Trading Setup Check (Strict Evidence Quality Gate)
                if evidence.is_tradable:
                    trade_direction = "BUY" if evidence.direction == "BULLISH" else "SELL"
                    trade_confidence = evidence.confidence
                    participating_strats = evidence.agreeing_agents or ["CryptoTrendAgent"]

                    signal_payload = {
                        "symbol": sym,
                        "exchange": exchange,
                        "direction": trade_direction,
                        "confidence": round(trade_confidence, 3),
                        "entry_price": float(p_feat.price),
                        "regime": mtf_res.get("overall_regime"),
                        "strategies": participating_strats,
                        "evidence_families": list(evidence.evidence_families),
                        "diversity_score": round(evidence.diversity_score, 2),
                        "timestamp": now
                    }
                    logger.info(
                        f"🚀 [EVIDENCE TRADE SIGNAL] {sym} -> {trade_direction} on {exchange} "
                        f"(Conf: {trade_confidence:.2f}, Div: {evidence.diversity_score:.2f}, "
                        f"Families: {list(evidence.evidence_families)}, Strats: {participating_strats})"
                    )
                    await self.bus.publish(Channel.SIGNALS_UNVERIFIED, signal_payload, source="TradingCore")
                elif candidates and evidence.rejection_reason:
                    logger.debug(
                        f"[CONSENSUS FILTERED] {sym}: Rejected setup ({evidence.rejection_reason}) "
                        f"Conflicted: {evidence.conflicted_agents}, Candidates: {candidate_names}"
                    )

            except Exception as err:
                logger.error(f"[SCAN ERROR] Exception scanning {sym}: {err}", exc_info=True)
            finally:
                # Cooperative yield between symbols to avoid pegging CPU core
                await asyncio.sleep(0.05)

    async def start(self):
        await self.initialize()
        self._running = True
        logger.info("Trading Core Engine active and running 24/7 scanning loop.")

        heartbeat_counter = 0
        while self._running:
            try:
                await self.run_scan_cycle()
                heartbeat_counter += 1
                if heartbeat_counter >= 10:
                    await self.send_heartbeat()
                    heartbeat_counter = 0
                await asyncio.sleep(8.0)
            except Exception as e:
                logger.error(f"Error in trading core main loop: {e}", exc_info=True)
                await asyncio.sleep(8.0)

    async def stop(self):
        self._running = False
        await self.binance_client.close()
        await self.deriv_client.disconnect()
        await self.bus.close()
        logger.info("Trading Core Engine gracefully stopped.")


if __name__ == "__main__":
    service = TradingCoreService()
    try:
        asyncio.run(service.start())
    except (KeyboardInterrupt, SystemExit):
        asyncio.run(service.stop())
