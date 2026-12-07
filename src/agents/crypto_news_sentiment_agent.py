"""
Crypto News Sentiment Agent for Binance AI Bot Milestone 4.
Consumes normalized market news sentiment signals via Redis (port 6379),
falling back to shared disk snapshot and SQLite WAL database.
"""

import os
import json
import time
import sqlite3
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
import logging

try:
    import redis
    HAS_REDIS = True
except ImportError:
    redis = None
    HAS_REDIS = False

from src.agents.base_strategy_agent import BaseStrategyAgent
from src.strategy.signal import (
    StrategySignal,
    SignalDirection,
    SignalStatus,
    RejectionReason,
)

logger = logging.getLogger("NEWS_SENTIMENT_AGENT")

SHARED_DIR = r"c:\Users\user\Documents\trading\shared_signals"
SNAPSHOT_PATH = os.path.join(SHARED_DIR, "sentiment_snapshot.json")
DB_PATH = os.path.join(SHARED_DIR, "news_sentiment.db")


class CryptoNewsSentimentAgent(BaseStrategyAgent):
    """
    Evaluates news and sentiment signals for cryptocurrency trading pairs.
    """

    def __init__(
        self,
        primary_timeframe: str = "15m",
        redis_host: str = "127.0.0.1",
        redis_port: int = 6379,
        redis_db: int = 0,
        snapshot_path: str = SNAPSHOT_PATH,
        db_path: str = DB_PATH,
    ):
        super().__init__(
            name="CryptoNewsSentimentAgent",
            primary_timeframe=primary_timeframe,
            timeframe_profile=["15m", "1h", "4h"],
        )
        self.redis_host = redis_host
        self.redis_port = redis_port
        self.redis_db = redis_db
        self.snapshot_path = snapshot_path
        self.db_path = db_path

        self._redis_client = None
        self._signal_cache: Dict[str, Dict[str, Any]] = {}
        self._last_snapshot_mtime: float = 0.0
        self._init_redis()

    def _init_redis(self):
        if HAS_REDIS and redis is not None:
            try:
                self._redis_client = redis.Redis(
                    host=self.redis_host,
                    port=self.redis_port,
                    db=self.redis_db,
                    socket_timeout=0.1,
                    decode_responses=True,
                )
            except Exception as e:
                logger.debug(f"[NEWS_AGENT] Redis init deferred: {e}")
                self._redis_client = None

    @staticmethod
    def extract_base_asset(symbol: str) -> str:
        s = symbol.upper()
        for quote in ("USDT", "USDC", "FDUSD", "BUSD", "USD", "EUR", "GBP"):
            if s.endswith(quote):
                rem = s[:-len(quote)]
                if rem.startswith("CRY"):
                    return rem[3:]
                return rem
        if s.startswith("CRY") and s.endswith("USD"):
            return s[3:-3]
        return s.split("/")[0]

    def validate_data(
        self,
        symbol: str,
        feature_snapshots: Dict[str, Dict[str, Any]],
        watcher_health: Dict[str, Any],
        allow_offline: bool = False,
    ) -> Optional[RejectionReason]:
        # News agent consumes textual sentiment signals and does not require 30 candles
        return None

    def validate_regime(self, regime_snapshot: Dict[str, Any]) -> Optional[RejectionReason]:
        if not regime_snapshot:
            return RejectionReason.REGIME_NOT_READY
        overall = regime_snapshot.get("overall_regime", "INSUFFICIENT_DATA")
        if overall in ("INSUFFICIENT_DATA", "NOT_READY"):
            return RejectionReason.REGIME_NOT_READY
        return None

    def get_latest_news_signal(self, base_asset: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        # 1. Check in-memory cache
        cached = self._signal_cache.get(base_asset)
        if cached and cached.get("_cached_until", 0) > now:
            return cached

        # 2. Try Redis HGET
        if self._redis_client is not None:
            try:
                raw = self._redis_client.hget("sentiment:latest", base_asset)
                if not raw and base_asset != "MACRO":
                    raw = self._redis_client.hget("sentiment:latest", "MACRO")
                if not raw and base_asset != "BTC":
                    # Check BTC systematic spillover
                    btc_raw = self._redis_client.hget("sentiment:latest", "BTC")
                    if btc_raw:
                        btc_data = json.loads(btc_raw)
                        btc_sig = btc_data.get("data", btc_data)
                        if str(btc_sig.get("impact_level", "")).upper() == "CRITICAL":
                            raw = btc_raw
                if raw:
                    data = json.loads(raw)
                    sig_data = data.get("data", data)
                    sig_data["_cached_until"] = now + 15.0
                    self._signal_cache[base_asset] = sig_data
                    return sig_data
            except Exception as e:
                logger.debug(f"[NEWS_AGENT] Redis read failed, using disk fallback: {e}")

        # 3. Try Snapshot JSON
        if os.path.exists(self.snapshot_path):
            try:
                mtime = os.path.getmtime(self.snapshot_path)
                if mtime != self._last_snapshot_mtime:
                    with open(self.snapshot_path, "r", encoding="utf-8") as f:
                        snap = json.load(f)
                    self._last_snapshot_mtime = mtime
                    latest_by_asset = snap.get("latest_by_asset", {})
                    for a, s_data in latest_by_asset.items():
                        s_data["_cached_until"] = now + 30.0
                        self._signal_cache[a] = s_data

                if base_asset in self._signal_cache:
                    return self._signal_cache[base_asset]
                if "MACRO" in self._signal_cache:
                    return self._signal_cache["MACRO"]
                if "BTC" in self._signal_cache:
                    btc_sig = self._signal_cache["BTC"]
                    if str(btc_sig.get("impact_level", "")).upper() == "CRITICAL":
                        return btc_sig
            except Exception as e:
                logger.debug(f"[NEWS_AGENT] Snapshot read failed, using SQLite fallback: {e}")

        # 4. Try SQLite WAL
        if os.path.exists(self.db_path):
            try:
                conn = sqlite3.connect(self.db_path, timeout=1.0)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                row = cur.execute(
                    "SELECT * FROM news_sentiment WHERE primary_asset IN (?, 'MACRO', 'BTC') ORDER BY timestamp DESC LIMIT 1",
                    (base_asset,)
                ).fetchone()
                conn.close()
                if row:
                    res = dict(row)
                    if res.get("primary_asset") == "BTC" and base_asset != "BTC":
                        if str(res.get("impact_level", "")).upper() != "CRITICAL":
                            res = None
                    if res:
                        res["_cached_until"] = now + 60.0
                        self._signal_cache[base_asset] = res
                        return res
            except Exception as e:
                logger.debug(f"[NEWS_AGENT] SQLite query error: {e}")

        return None

    def _evaluate_internal(
        self,
        symbol: str,
        feature_snapshots: Dict[str, Dict[str, Any]],
        regime_snapshot: Dict[str, Any],
        structure_snapshot: Dict[str, Any],
        watcher_health: Dict[str, Any],
        timestamp: float,
    ) -> StrategySignal:
        base_asset = self.extract_base_asset(symbol)
        news = self.get_latest_news_signal(base_asset)

        overall_regime = regime_snapshot.get("overall_regime", "UNCERTAIN")
        regime_conf = regime_snapshot.get("confidence", 0.0)
        mkt_quality = regime_snapshot.get("market_quality", 0.0)
        mtf_align = regime_snapshot.get("alignment", 0.0)

        if not news:
            return self.abstain(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                reason=RejectionReason.INSUFFICIENT_DATA,
                timestamp=timestamp,
            )

        # Parse fields
        score = float(news.get("sentiment_score", 0.0))
        polarity = str(news.get("sentiment_polarity", "NEUTRAL")).upper()
        conf = float(news.get("sentiment_confidence", 0.0))
        impact = str(news.get("impact_level", "LOW")).upper()
        bias = str(news.get("actionable_bias", "HOLD")).upper()
        vol_warn = bool(news.get("volatility_warning", False))
        expires_at_str = news.get("expires_at", "")
        macro_cat = str(news.get("macro_category", "")).upper()

        # Parse published timestamp and compute decay
        pub_ts = news.get("timestamp")
        if isinstance(pub_ts, (int, float)):
            pub_time = float(pub_ts)
        elif isinstance(pub_ts, str):
            try:
                pub_time = datetime.fromisoformat(pub_ts.replace("Z", "+00:00")).timestamp()
            except Exception:
                pub_time = timestamp
        else:
            pub_time = timestamp

        elapsed_sec = max(timestamp - pub_time, 0.0)

        # Half-life and max TTL configuration
        if macro_cat == "MACRO_REGULATORY":
            t_half = 7200.0
            max_ttl = 21600.0
        elif impact in ("CRITICAL", "HIGH"):
            t_half = 1800.0
            max_ttl = 7200.0
        elif impact == "MEDIUM":
            t_half = 900.0
            max_ttl = 3600.0
        else:
            t_half = 600.0
            max_ttl = 1800.0

        # Check Expiration by TTL
        if elapsed_sec > max_ttl:
            return self.abstain(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                reason=RejectionReason.EXPIRED,
                timestamp=timestamp,
            )

        # Check Expiration by ISO timestamp
        if expires_at_str:
            try:
                exp_ts = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00")).timestamp()
                if timestamp > exp_ts:
                    return self.abstain(
                        symbol=symbol,
                        timeframe=self.primary_timeframe,
                        regime=overall_regime,
                        regime_confidence=regime_conf,
                        market_quality=mkt_quality,
                        timeframe_alignment=mtf_align,
                        reason=RejectionReason.EXPIRED,
                        timestamp=timestamp,
                    )
            except Exception:
                pass

        # Compute half-life decay factor
        decay_factor = 2.0 ** (-elapsed_sec / t_half)

        # Relevance determination
        primary = news.get("primary_asset", "")
        rel_assets = news.get("relevant_assets", [])
        if isinstance(rel_assets, str):
            try:
                rel_assets = json.loads(rel_assets)
            except Exception:
                rel_assets = [rel_assets]

        if primary == base_asset or base_asset in rel_assets:
            relevance = 1.0
        elif primary in ("MACRO", "GENERAL", "CRYPTO"):
            relevance = 0.85
        elif primary == "BTC" and impact == "CRITICAL":
            relevance = 0.80
        else:
            return self.abstain(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                reason=RejectionReason.LOW_CONFIDENCE,
                timestamp=timestamp,
            )

        entry_ctx = {
            "title": news.get("title", ""),
            "source": news.get("source", ""),
            "sentiment_score": score,
            "sentiment_polarity": polarity,
            "sentiment_confidence": conf,
            "impact_level": impact,
            "volatility_warning": vol_warn,
            "actionable_bias": bias,
            "expires_at": expires_at_str,
            "news_id": news.get("signal_id", ""),
            "primary_asset": primary,
            "decay_factor": round(decay_factor, 4),
        }

        # Volatility / Risk-off Halt check
        if bias == "RISK_OFF_HALT":
            return self.build_signal(
                symbol=symbol,
                direction=SignalDirection.BEARISH if score < 0 else SignalDirection.ABSTAIN,
                confidence=0.95,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                timeframe=self.primary_timeframe,
                entry_context=entry_ctx,
                supporting_evidence={"risk_off_halt": 1.0},
                conflicting_evidence={"volatility_warning": 1.0 if vol_warn else 0.0},
                status=SignalStatus.CANDIDATE,
                timestamp=timestamp,
            )

        if vol_warn and abs(score) < 0.20:
            return self.reject(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                reason=RejectionReason.LOW_CONFIDENCE,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                supporting_evidence={},
                conflicting_evidence={"volatility_warning": 1.0},
                timestamp=timestamp,
            )

        # Determine Direction
        if (polarity == "BULLISH" or bias == "LONG") and score >= 0.20 and conf >= 0.50:
            direction = SignalDirection.BULLISH
        elif (polarity == "BEARISH" or bias == "SHORT") and score <= -0.20 and conf >= 0.50:
            direction = SignalDirection.BEARISH
        else:
            return self.abstain(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                reason=RejectionReason.LOW_CONFIDENCE,
                timestamp=timestamp,
            )

        # Impact multiplier
        impact_multipliers = {"LOW": 0.8, "MEDIUM": 1.0, "HIGH": 1.1, "CRITICAL": 1.2}
        mult = impact_multipliers.get(impact, 1.0)

        final_conf = min(round(abs(score) * conf * mult * relevance * decay_factor, 4), 0.95)
        if final_conf < 0.20:
            return self.abstain(
                symbol=symbol,
                timeframe=self.primary_timeframe,
                regime=overall_regime,
                regime_confidence=regime_conf,
                market_quality=mkt_quality,
                timeframe_alignment=mtf_align,
                reason=RejectionReason.LOW_CONFIDENCE,
                timestamp=timestamp,
            )

        status = SignalStatus.CANDIDATE if final_conf >= 0.55 else SignalStatus.ABSTAINED

        return self.build_signal(
            symbol=symbol,
            direction=direction,
            confidence=final_conf,
            regime=overall_regime,
            regime_confidence=regime_conf,
            market_quality=mkt_quality,
            timeframe_alignment=mtf_align,
            timeframe=self.primary_timeframe,
            entry_context=entry_ctx,
            supporting_evidence={"sentiment_score": abs(score) * 0.4, "confidence": conf * 0.3},
            status=status,
            timestamp=timestamp,
        )
