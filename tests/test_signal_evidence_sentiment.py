"""
Unit and integration tests for FeatureFamily.SENTIMENT and authoritative News Sentiment Veto
in Signal Evidence Consensus Framework.
"""

import pytest
import time
from src.strategy.signal import (
    StrategySignal,
    SignalDirection,
    SignalStatus,
    SignalTier,
    RejectionReason,
)
from src.consensus.signal_evidence_framework import (
    FeatureFamily,
    AGENT_FAMILY_MAP,
    EvidenceWeightedConsensus,
    compute_evidence_consensus,
)


def _make_signal(
    strategy: str,
    direction: SignalDirection,
    confidence: float,
    status: SignalStatus = SignalStatus.CANDIDATE,
    entry_context: dict = None,
    rejection_reason: RejectionReason = None,
) -> StrategySignal:
    ts = time.time()
    return StrategySignal(
        signal_id=f"sig_{strategy}_{int(ts)}",
        symbol="BTCUSDT",
        strategy=strategy,
        timestamp=ts,
        timeframe="15m",
        direction=direction,
        confidence=confidence,
        regime="UPTREND",
        regime_confidence=0.85,
        market_quality=80.0,
        timeframe_alignment=0.80,
        entry_context=entry_context or {},
        invalidation_context={},
        supporting_evidence={"feature": 0.5},
        conflicting_evidence={},
        data_quality={"score": 1.0},
        status=status,
        rejection_reason=rejection_reason,
        tier=SignalTier.A if confidence >= 0.75 else SignalTier.B,
        created_at=ts,
        expires_at=ts + 300,
    )


def test_sentiment_feature_family_diversity_boost():
    """
    Verifies that CryptoNewsSentimentAgent adds FeatureFamily.SENTIMENT,
    increasing evidence diversity to 1.0 and boosting composite confidence.
    """
    signals = [
        _make_signal("CryptoTrendAgent", SignalDirection.BULLISH, 0.80),
        _make_signal("CryptoMomentumAgent", SignalDirection.BULLISH, 0.75),
        _make_signal(
            "CryptoNewsSentimentAgent",
            SignalDirection.BULLISH,
            0.85,
            entry_context={
                "sentiment_score": 0.80,
                "sentiment_polarity": "BULLISH",
                "sentiment_confidence": 0.85,
                "impact_level": "HIGH",
            },
        ),
    ]

    consensus = compute_evidence_consensus("BTCUSDT", signals)

    assert consensus.direction == "BULLISH"
    assert "SENTIMENT" in consensus.evidence_families
    assert "TREND" in consensus.evidence_families
    assert "MOMENTUM" in consensus.evidence_families
    # 3 families -> min(3 / 3.0, 1.0) == 1.0
    assert consensus.diversity_score == 1.0
    assert consensus.confidence >= 0.70
    assert consensus.is_tradable is True
    assert consensus.rejection_reason is None


def test_sentiment_veto_on_extreme_bearish_news():
    """
    Verifies that severe bearish news authoritative veto suppresses technical bullish setups
    to CONFLICTED, confidence = 0.0, and is_tradable = False.
    """
    signals = [
        _make_signal("CryptoTrendAgent", SignalDirection.BULLISH, 0.80),
        _make_signal("CryptoMomentumAgent", SignalDirection.BULLISH, 0.80),
        _make_signal("CryptoStructureAgent", SignalDirection.BULLISH, 0.80),
        _make_signal(
            "CryptoNewsSentimentAgent",
            SignalDirection.BEARISH,
            0.85,
            entry_context={
                "sentiment_score": -0.80,
                "sentiment_polarity": "BEARISH",
                "sentiment_confidence": 0.90,
                "impact_level": "CRITICAL",
                "news_id": "news_sec_lawsuit",
            },
        ),
    ]

    consensus = compute_evidence_consensus("BTCUSDT", signals)

    assert consensus.direction == "CONFLICTED"
    assert consensus.confidence == 0.0
    assert consensus.diversity_score == 0.0
    assert consensus.is_tradable is False
    assert consensus.rejection_reason is not None
    assert "NEWS_VETO" in consensus.rejection_reason
    assert "CryptoNewsSentimentAgent" in consensus.conflicted_agents


def test_sentiment_veto_on_extreme_bullish_news_when_technicals_bearish():
    """
    Verifies that severe bullish news veto suppresses technical bearish setups.
    """
    signals = [
        _make_signal("CryptoTrendAgent", SignalDirection.BEARISH, 0.75),
        _make_signal("CryptoMomentumAgent", SignalDirection.BEARISH, 0.75),
        _make_signal(
            "CryptoNewsSentimentAgent",
            SignalDirection.BULLISH,
            0.85,
            entry_context={
                "sentiment_score": 0.85,
                "sentiment_polarity": "BULLISH",
                "sentiment_confidence": 0.90,
                "impact_level": "HIGH",
            },
        ),
    ]

    consensus = compute_evidence_consensus("BTCUSDT", signals)

    assert consensus.direction == "CONFLICTED"
    assert consensus.confidence == 0.0
    assert consensus.is_tradable is False
    assert consensus.rejection_reason is not None
    assert "NEWS_VETO" in consensus.rejection_reason


def test_sentiment_veto_on_risk_off_halt():
    """
    Verifies that actionable_bias == 'RISK_OFF_HALT' triggers an immediate veto.
    """
    signals = [
        _make_signal("CryptoTrendAgent", SignalDirection.BULLISH, 0.85),
        _make_signal("CryptoMomentumAgent", SignalDirection.BULLISH, 0.80),
        _make_signal(
            "CryptoNewsSentimentAgent",
            SignalDirection.ABSTAIN,
            0.95,
            status=SignalStatus.CANDIDATE,
            entry_context={
                "sentiment_score": -0.90,
                "actionable_bias": "RISK_OFF_HALT",
                "impact_level": "CRITICAL",
                "news_id": "macro_war_escalation",
            },
        ),
    ]

    consensus = compute_evidence_consensus("BTCUSDT", signals)

    assert consensus.direction == "CONFLICTED"
    assert consensus.confidence == 0.0
    assert consensus.is_tradable is False
    assert consensus.rejection_reason is not None
    assert "NEWS_VETO_RISK_OFF_HALT" in consensus.rejection_reason


def test_stale_news_non_dilution_and_expiry():
    """
    Verifies that expired / stale news signals (SignalStatus.ABSTAINED with STALE_DATA / EXPIRED)
    do not dilute consensus confidence or trigger erroneous vetos.
    """
    signals = [
        _make_signal("CryptoTrendAgent", SignalDirection.BULLISH, 0.80),
        _make_signal("CryptoMomentumAgent", SignalDirection.BULLISH, 0.75),
        _make_signal(
            "CryptoNewsSentimentAgent",
            SignalDirection.ABSTAIN,
            0.0,
            status=SignalStatus.ABSTAINED,
            rejection_reason=RejectionReason.STALE_DATA,
            entry_context={
                "sentiment_score": -0.80,
                "actionable_bias": "RISK_OFF_HALT",
            },
        ),
    ]

    consensus = compute_evidence_consensus("BTCUSDT", signals)

    # Technical consensus should resolve normally without veto
    assert consensus.direction == "BULLISH"
    assert consensus.confidence >= 0.60
    assert consensus.rejection_reason is None
    assert consensus.is_tradable is True
