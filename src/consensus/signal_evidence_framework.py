"""
Signal Evidence & Consensus Framework for Binance AI Bot.
Implements evidence diversity scoring, multi-family confirmation,
and explicit conflict detection to eliminate single-agent false breakouts.
"""

from enum import Enum
from dataclasses import dataclass, field
from typing import Dict, List, Set, Optional
import logging

from src.strategy.signal import StrategySignal, SignalDirection, SignalStatus, RejectionReason

logger = logging.getLogger("SIGNAL_EVIDENCE")


class FeatureFamily(str, Enum):
    TREND = "TREND"                   # EMA alignment, ADX, DI dominance
    MOMENTUM = "MOMENTUM"             # RSI, MACD, ROC
    BREAKOUT = "BREAKOUT"             # Support/resistance breakout, range expansion
    MEAN_REVERSION = "MEAN_REVERSION" # Bollinger extremes, RSI exhaustion
    STRUCTURE = "STRUCTURE"           # Market structure, HH/HL, break of structure
    VOLATILITY = "VOLATILITY"         # ATR, volatility squeeze/expansion
    SENTIMENT = "SENTIMENT"           # News NLP sentiment, breaking macro alerts, entity valence


# Map strategy agents to primary evidence families
AGENT_FAMILY_MAP: Dict[str, List[FeatureFamily]] = {
    "CryptoTrendAgent": [FeatureFamily.TREND, FeatureFamily.MOMENTUM],
    "CryptoMomentumAgent": [FeatureFamily.MOMENTUM, FeatureFamily.TREND],
    "CryptoBreakoutAgent": [FeatureFamily.BREAKOUT, FeatureFamily.VOLATILITY],
    "CryptoMeanReversionAgent": [FeatureFamily.MEAN_REVERSION, FeatureFamily.VOLATILITY],
    "CryptoStructureAgent": [FeatureFamily.STRUCTURE, FeatureFamily.TREND],
    "CryptoNewsSentimentAgent": [FeatureFamily.SENTIMENT, FeatureFamily.VOLATILITY],
}


@dataclass
class EvidenceWeightedConsensus:
    """
    Evaluates consensus based on evidence diversity, multi-family agreement,
    and opposing conflict detection.
    """
    symbol: str
    direction: str                     # "BULLISH", "BEARISH", "NEUTRAL", or "CONFLICTED"
    confidence: float                  # 0.0 to 1.0 setup confidence
    evidence_families: Set[str]        # Distinct feature families supporting signal
    conflicted_agents: List[str]       # Active agents opposing the consensus direction
    agreeing_agents: List[str]         # Active agents agreeing with consensus
    diversity_score: float             # 0.0 (single family) to 1.0 (broad confirmation)
    rejection_reason: Optional[str] = None

    @property
    def is_tradable(self) -> bool:
        """
        True only if:
        1. Direction is strictly BULLISH or BEARISH (not CONFLICTED or NEUTRAL)
        2. High setup confidence (>= 0.60)
        3. Multi-family evidence diversity (>= 0.40, at least 2 distinct families)
        4. No strong opposing conflict (fewer than 2 active opposing agents)
        """
        return (
            self.direction in ["BULLISH", "BEARISH"]
            and self.confidence >= 0.60
            and self.diversity_score >= 0.40
            and len(self.conflicted_agents) < 2
            and self.rejection_reason is None
        )


def _evaluate_news_sentiment_veto(
    symbol: str,
    preliminary_direction: str,
    sentiment_signals: List[StrategySignal],
) -> Optional[str]:
    """
    Evaluates whether an active sentiment signal mandates an authoritative veto over
    the preliminary technical consensus.
    Returns rejection_reason string if vetoed, or None if approved.
    """
    for sig in sentiment_signals:
        ctx = sig.entry_context or {}
        sentiment_score = float(ctx.get("sentiment_score", 0.0))
        impact_level = str(ctx.get("impact_level", "LOW")).upper()
        actionable_bias = str(ctx.get("actionable_bias", "HOLD")).upper()
        volatility_warning = bool(ctx.get("volatility_warning", False))
        conf = sig.confidence

        # Veto Rule 1: RISK_OFF_HALT
        if actionable_bias == "RISK_OFF_HALT":
            return f"NEWS_VETO_RISK_OFF_HALT_{ctx.get('news_id', 'unknown')}"

        # Veto Rule 2: Extreme Opposing Sentiment Polarity or Opposing Direction
        if preliminary_direction == "BULLISH":
            if (sig.direction in (SignalDirection.BEARISH, "BEARISH") or sentiment_score <= -0.50) and conf >= 0.55:
                return f"NEWS_VETO_OPPOSING_BEARISH_SCORE_{sentiment_score:.2f}_CONF_{conf:.2f}"
            if impact_level in ("HIGH", "CRITICAL") and sentiment_score < -0.25:
                return f"NEWS_VETO_BEARISH_SHOCK_{impact_level}"

        elif preliminary_direction == "BEARISH":
            if (sig.direction in (SignalDirection.BULLISH, "BULLISH") or sentiment_score >= 0.50) and conf >= 0.55:
                return f"NEWS_VETO_OPPOSING_BULLISH_SCORE_{sentiment_score:.2f}_CONF_{conf:.2f}"
            if impact_level in ("HIGH", "CRITICAL") and sentiment_score > 0.25:
                return f"NEWS_VETO_BULLISH_SHOCK_{impact_level}"

        # Veto Rule 3: Extreme Volatility Warning without alignment
        if volatility_warning and conf >= 0.70 and preliminary_direction not in ("BULLISH", "BEARISH"):
            return "NEWS_VETO_VOLATILITY_WARNING_ACTIVE"

    return None


def compute_evidence_consensus(
    symbol: str,
    signals: List[StrategySignal],
    agent_weights: Optional[Dict[str, float]] = None
) -> EvidenceWeightedConsensus:
    """
    Computes evidence-weighted consensus across specialist signals:
    1. Groups candidate signals by direction (BULLISH vs. BEARISH).
    2. Maps each agreeing agent to its feature families.
    3. Detects direct conflict between opposing candidate signals.
    4. Calculates diversity score = (distinct feature families supporting) / 5.
    5. Weights confidence by agent reputation weights.
    """
    weights = agent_weights or {}
    
    # Filter active candidates
    candidates = [s for s in signals if s.status == SignalStatus.CANDIDATE]
    
    if not candidates:
        return EvidenceWeightedConsensus(
            symbol=symbol,
            direction="NEUTRAL",
            confidence=0.0,
            evidence_families=set(),
            conflicted_agents=[],
            agreeing_agents=[],
            diversity_score=0.0,
            rejection_reason="NO_CANDIDATE_SIGNALS"
        )

    bullish_signals = [
        s for s in candidates
        if s.direction in [SignalDirection.BULLISH, "BULLISH", "BUY", "CALL"]
    ]
    bearish_signals = [
        s for s in candidates
        if s.direction in [SignalDirection.BEARISH, "BEARISH", "SELL", "PUT"]
    ]

    bullish_families: Set[str] = set()
    for s in bullish_signals:
        fams = getattr(s, "evidence_families", None)
        if fams:
            for fam in fams:
                bullish_families.add(fam.value if hasattr(fam, "value") else str(fam))
        else:
            for fam in AGENT_FAMILY_MAP.get(s.strategy, []):
                bullish_families.add(fam.value if hasattr(fam, "value") else str(fam))

    bearish_families: Set[str] = set()
    for s in bearish_signals:
        fams = getattr(s, "evidence_families", None)
        if fams:
            for fam in fams:
                bearish_families.add(fam.value if hasattr(fam, "value") else str(fam))
        else:
            for fam in AGENT_FAMILY_MAP.get(s.strategy, []):
                bearish_families.add(fam.value if hasattr(fam, "value") else str(fam))

    # Weighted scores
    bull_weight = sum(weights.get(s.strategy, 1.0) * s.confidence for s in bullish_signals)
    bear_weight = sum(weights.get(s.strategy, 1.0) * s.confidence for s in bearish_signals)

    # Preliminary direction based on weight dominance
    prelim_dir = "BULLISH" if bull_weight > bear_weight else ("BEARISH" if bear_weight > bull_weight else "NEUTRAL")

    # Authoritative News Sentiment Veto: Evaluated before generic conflict check
    # so high-impact breaking news vetoes take precedence over generic specialist conflict
    sentiment_signals = [
        s for s in signals
        if s.strategy == "CryptoNewsSentimentAgent"
        and s.rejection_reason not in (
            RejectionReason.STALE_DATA,
            RejectionReason.EXPIRED,
            RejectionReason.DATA_NOT_READY,
            RejectionReason.INSUFFICIENT_DATA,
            "STALE_DATA",
            "EXPIRED",
            "DATA_NOT_READY",
            "INSUFFICIENT_DATA",
        )
    ]
    if sentiment_signals and prelim_dir in ("BULLISH", "BEARISH"):
        veto_reason = _evaluate_news_sentiment_veto(symbol, prelim_dir, sentiment_signals)
        if veto_reason:
            return EvidenceWeightedConsensus(
                symbol=symbol,
                direction="CONFLICTED",
                confidence=0.0,
                evidence_families=bullish_families | bearish_families,
                conflicted_agents=[s.strategy for s in sentiment_signals],
                agreeing_agents=[],
                diversity_score=0.0,
                rejection_reason=veto_reason
            )

    # Conflict Detection: If both directions have strong candidates
    if bullish_signals and bearish_signals:
        weight_diff = abs(bull_weight - bear_weight)
        min_weight = min(bull_weight, bear_weight)
        # If the opposing side has more than 50% of the dominant side's weight, mark CONFLICTED
        if min_weight > 0.40 and (weight_diff / (bull_weight + bear_weight) < 0.35):
            return EvidenceWeightedConsensus(
                symbol=symbol,
                direction="CONFLICTED",
                confidence=0.0,
                evidence_families=bullish_families | bearish_families,
                conflicted_agents=[s.strategy for s in bearish_signals if bull_weight >= bear_weight] or [s.strategy for s in bullish_signals],
                agreeing_agents=[],
                diversity_score=len(bullish_families | bearish_families) / 5.0,
                rejection_reason="OPPOSING_SPECIALIST_CONFLICT"
            )

    # Determine winning direction
    if bull_weight > bear_weight:
        direction = "BULLISH"
        winning_signals = bullish_signals
        opposing_signals = bearish_signals
        winning_families = bullish_families
    elif bear_weight > bull_weight:
        direction = "BEARISH"
        winning_signals = bearish_signals
        opposing_signals = bullish_signals
        winning_families = bearish_families
    else:
        return EvidenceWeightedConsensus(
            symbol=symbol,
            direction="NEUTRAL",
            confidence=0.0,
            evidence_families=set(),
            conflicted_agents=[],
            agreeing_agents=[],
            diversity_score=0.0,
            rejection_reason="TIE_NO_DOMINANT_DIRECTION"
        )

    # Diversity score based on distinct families: TREND, MOMENTUM, BREAKOUT, MEAN_REVERSION, STRUCTURE, SENTIMENT, VOLATILITY
    diversity_score = min(len(winning_families) / 3.0, 1.0)

    # Calculate confidence:
    # Base confidence = average confidence of winning agents
    avg_cand_conf = sum(s.confidence for s in winning_signals) / len(winning_signals)
    # Agent reputation multiplier
    avg_reputation = sum(weights.get(s.strategy, 1.0) for s in winning_signals) / len(winning_signals)
    
    # Composite setup confidence
    composite_confidence = round(avg_cand_conf * min(avg_reputation, 1.3) * (0.7 + 0.3 * diversity_score), 3)
    composite_confidence = min(composite_confidence, 0.98)

    conflicted_names = [s.strategy for s in opposing_signals]
    agreeing_names = [s.strategy for s in winning_signals]

    rejection_reason = None
    if composite_confidence < 0.60:
        rejection_reason = f"LOW_CONFIDENCE_{composite_confidence:.2f}_LT_0.60"
    elif diversity_score < 0.40:
        rejection_reason = f"LOW_DIVERSITY_{diversity_score:.2f}_SINGLE_FAMILY"
    elif len(conflicted_names) >= 2:
        rejection_reason = f"EXCESSIVE_CONFLICT_{len(conflicted_names)}_OPPOSING"

    return EvidenceWeightedConsensus(
        symbol=symbol,
        direction=direction,
        confidence=composite_confidence,
        evidence_families=winning_families,
        conflicted_agents=conflicted_names,
        agreeing_agents=agreeing_names,
        diversity_score=diversity_score,
        rejection_reason=rejection_reason
    )
