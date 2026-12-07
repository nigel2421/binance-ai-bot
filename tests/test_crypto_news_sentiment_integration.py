"""
Integration tests for CryptoNewsSentimentAgent, multi-tier ingestion fallback
(In-Memory -> Redis -> Snapshot JSON -> SQLite WAL), asset matching,
and end-to-end consensus integration.
"""

import os
import json
import time
import sqlite3
import pytest
from unittest.mock import MagicMock, patch

from src.agents.crypto_news_sentiment_agent import (
    CryptoNewsSentimentAgent,
    SNAPSHOT_PATH,
    DB_PATH,
)
from src.strategy.signal import SignalDirection, SignalStatus, SignalTier
from src.strategy.strategy_team import CryptoStrategyTeam
from src.consensus.signal_evidence_framework import (
    FeatureFamily,
    compute_evidence_consensus,
)


@pytest.fixture
def temp_environment(tmp_path):
    """Provides temporary snapshot JSON and SQLite DB paths."""
    snap_path = str(tmp_path / "sentiment_snapshot.json")
    db_path = str(tmp_path / "news_sentiment.db")

    # Create empty snapshot
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump({
            "version": "1.0",
            "updated_at": "2026-11-14T06:00:00Z",
            "volatility_warning_active": False,
            "active_volatility_events": [],
            "latest_by_asset": {},
            "recent_signals": [],
        }, f)

    # Create SQLite table
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE news_sentiment (
            signal_id TEXT PRIMARY KEY,
            timestamp REAL,
            source TEXT,
            title TEXT,
            raw_summary TEXT,
            url TEXT,
            primary_asset TEXT,
            relevant_assets TEXT,
            sentiment_score REAL,
            sentiment_polarity TEXT,
            sentiment_confidence REAL,
            impact_level TEXT,
            volatility_warning INTEGER,
            macro_category TEXT,
            actionable_bias TEXT,
            expires_at TEXT,
            created_at REAL
        )
    """)
    conn.commit()
    conn.close()

    return snap_path, db_path


def test_crypto_news_sentiment_agent_redis_reading():
    """
    Verifies that CryptoNewsSentimentAgent queries Redis hash sentiment:latest when available.
    """
    agent = CryptoNewsSentimentAgent(redis_host="127.0.0.1", redis_port=6379)
    mock_redis = MagicMock()
    mock_data = {
        "signal_id": "redis_btc_01",
        "timestamp": time.time(),
        "primary_asset": "BTC",
        "sentiment_score": 0.75,
        "sentiment_polarity": "BULLISH",
        "sentiment_confidence": 0.85,
        "impact_level": "HIGH",
        "actionable_bias": "LONG",
        "volatility_warning": False,
    }
    mock_redis.hget.return_value = json.dumps({"data": mock_data})
    agent._redis_client = mock_redis

    signal = agent.get_latest_news_signal("BTC")

    assert signal is not None
    assert signal.get("signal_id") == "redis_btc_01"
    assert signal.get("sentiment_score") == 0.75
    mock_redis.hget.assert_called_with("sentiment:latest", "BTC")


def test_crypto_news_sentiment_agent_snapshot_fallback(temp_environment):
    """
    Verifies fallback reading from snapshot JSON when Redis is unavailable or returns None.
    """
    snap_path, db_path = temp_environment
    agent = CryptoNewsSentimentAgent(snapshot_path=snap_path, db_path=db_path)
    agent._redis_client = None  # Simulate Redis offline

    now = time.time()
    snapshot_data = {
        "version": "1.0",
        "updated_at": "2026-11-14T06:00:00Z",
        "latest_by_asset": {
            "ETH": {
                "signal_id": "snap_eth_01",
                "timestamp": now,
                "primary_asset": "ETH",
                "sentiment_score": -0.65,
                "sentiment_polarity": "BEARISH",
                "sentiment_confidence": 0.80,
                "impact_level": "HIGH",
                "actionable_bias": "SHORT",
                "volatility_warning": False,
            }
        },
        "recent_signals": [],
    }
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snapshot_data, f)

    signal = agent.get_latest_news_signal("ETH")

    assert signal is not None
    assert signal.get("signal_id") == "snap_eth_01"
    assert signal.get("sentiment_score") == -0.65
    assert signal.get("primary_asset") == "ETH"


def test_crypto_news_sentiment_agent_sqlite_wal_fallback(temp_environment):
    """
    Verifies fallback reading from SQLite database when snapshot doesn't contain the asset.
    """
    snap_path, db_path = temp_environment
    agent = CryptoNewsSentimentAgent(snapshot_path=snap_path, db_path=db_path)
    agent._redis_client = None

    now = time.time()
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO news_sentiment (
            signal_id, timestamp, source, title, primary_asset,
            sentiment_score, sentiment_polarity, sentiment_confidence,
            impact_level, actionable_bias, volatility_warning, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        "db_sol_01", now, "CryptoPanic", "Solana Ecosystem Growth", "SOL",
        0.82, "BULLISH", 0.90, "HIGH", "LONG", 0, now
    ))
    conn.commit()
    conn.close()

    signal = agent.get_latest_news_signal("SOL")

    assert signal is not None
    assert signal.get("signal_id") == "db_sol_01"
    assert signal.get("sentiment_score") == 0.82
    assert signal.get("primary_asset") == "SOL"


def test_asset_matching_symbols():
    """
    Verifies extract_base_asset correctly extracts base symbols for Binance USDT pairs
    and Deriv crypto pairs.
    """
    pairs = {
        "BTCUSDT": "BTC",
        "ETHUSDT": "ETH",
        "SOLUSDT": "SOL",
        "BNBUSDT": "BNB",
        "XRPUSDT": "XRP",
        "DOGEUSDT": "DOGE",
        "ADAUSDT": "ADA",
        "AVAXUSDT": "AVAX",
        "LINKUSDT": "LINK",
        "NEARUSDT": "NEAR",
        "cryBTCUSD": "BTC",
        "cryETHUSD": "ETH",
        "crySOLUSD": "SOL",
        "cryXRPUSD": "XRP",
    }
    for symbol, expected_base in pairs.items():
        assert CryptoNewsSentimentAgent.extract_base_asset(symbol) == expected_base


def test_macro_broadcast_and_btc_spillover(temp_environment):
    """
    Verifies that MACRO news applies to any crypto symbol,
    and CRITICAL BTC news spills over to altcoins.
    """
    snap_path, db_path = temp_environment
    agent = CryptoNewsSentimentAgent(snapshot_path=snap_path, db_path=db_path)
    agent._redis_client = None

    now = time.time()
    # 1. Macro news in snapshot
    snap_data = {
        "latest_by_asset": {
            "MACRO": {
                "signal_id": "macro_fomc",
                "timestamp": now,
                "primary_asset": "MACRO",
                "sentiment_score": 0.70,
                "sentiment_polarity": "BULLISH",
                "sentiment_confidence": 0.85,
                "impact_level": "HIGH",
                "actionable_bias": "LONG",
            }
        }
    }
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snap_data, f)

    # Searching for LINK should fall back to MACRO
    link_sig = agent.get_latest_news_signal("LINK")
    assert link_sig is not None
    assert link_sig.get("signal_id") == "macro_fomc"

    # 2. Critical BTC news spills over when no direct or macro news
    agent._signal_cache.clear()
    snap_data_btc = {
        "latest_by_asset": {
            "BTC": {
                "signal_id": "btc_crash",
                "timestamp": now,
                "primary_asset": "BTC",
                "sentiment_score": -0.90,
                "sentiment_polarity": "BEARISH",
                "sentiment_confidence": 0.95,
                "impact_level": "CRITICAL",
                "actionable_bias": "SHORT",
            }
        }
    }
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snap_data_btc, f)

    avax_sig = agent.get_latest_news_signal("AVAX")
    assert avax_sig is not None
    assert avax_sig.get("signal_id") == "btc_crash"


def test_end_to_end_strategy_team_and_consensus_integration(temp_environment):
    """
    Verifies full end-to-end integration:
    CryptoStrategyTeam evaluates market with CryptoNewsSentimentAgent reading news,
    and compute_evidence_consensus produces valid evidence consensus.
    """
    snap_path, db_path = temp_environment
    now = time.time()

    # Populate snapshot with bullish BTC news
    snap_data = {
        "latest_by_asset": {
            "BTC": {
                "signal_id": "btc_etf_inflow",
                "timestamp": now,
                "primary_asset": "BTC",
                "sentiment_score": 0.80,
                "sentiment_polarity": "BULLISH",
                "sentiment_confidence": 0.85,
                "impact_level": "HIGH",
                "actionable_bias": "LONG",
                "volatility_warning": False,
            }
        }
    }
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snap_data, f)

    team = CryptoStrategyTeam()
    # Inject temp paths into sentiment agent
    sentiment_agent = team.agents["CryptoNewsSentimentAgent"]
    sentiment_agent.snapshot_path = snap_path
    sentiment_agent.db_path = db_path
    sentiment_agent._redis_client = None

    w_health = {"state": "HEALTHY", "seconds_since_last_tick": 2.0}
    features = {
        "15m": {
            "price": 50000.0,
            "ema_fast": 50500.0,
            "ema_medium": 49800.0,
            "ema_slow": 49000.0,
            "trend_slope": 0.12,
            "adx": 28.0,
            "plus_di": 32.0,
            "minus_di": 12.0,
            "rsi": 62.0,
            "macd": 15.0,
            "macd_signal": 10.0,
            "macd_histogram": 5.0,
            "roc": 1.5,
            "bollinger_position": 0.6,
            "candle_count": 100,
        }
    }
    regime = {"overall_regime": "UPTREND", "confidence": 0.85, "market_quality": 85.0, "alignment": 0.8}
    struct = {
        "higher_highs_count": 4,
        "higher_lows_count": 4,
        "lower_highs_count": 1,
        "lower_lows_count": 1,
        "support_level": 49000.0,
        "resistance_level": 50450.0,
        "structure_state": "BULLISH_STRUCTURE",
    }

    signals = team.evaluate_market("BTCUSDT", features, regime, struct, w_health, allow_offline=True)

    assert len(signals) == 6
    news_sig = next(s for s in signals if s.strategy == "CryptoNewsSentimentAgent")
    assert news_sig.direction == SignalDirection.BULLISH
    assert news_sig.status == SignalStatus.CANDIDATE
    assert news_sig.confidence >= 0.55

    consensus = compute_evidence_consensus("BTCUSDT", signals)
    assert consensus.direction == "BULLISH"
    assert "SENTIMENT" in consensus.evidence_families
    assert consensus.diversity_score == 1.0
    assert consensus.is_tradable is True
