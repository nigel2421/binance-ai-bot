"""
Unit tests for BinanceEVGate with news sentiment probability calibration,
asymmetric loss aversion penalty, and volatility hurdle rate elevation.
"""

import pytest
from src.execution.ev_gate import BinanceEVGate, EVEvaluationResult


def test_ev_gate_baseline():
    """
    Verifies baseline EV gate evaluation without sentiment signals (backward compatibility).
    """
    gate = BinanceEVGate(min_win_probability=0.52, min_edge_pct=0.03)
    gate.set_symbol_win_rate("BTCUSDT", 0.55)

    res = gate.evaluate_trade(
        symbol="BTCUSDT",
        direction="BUY",
        signal_confidence=0.70,
        stake=10.0,
        payout_multiplier=1.95,
        slippage_fee_pct=0.015,
    )

    assert isinstance(res, EVEvaluationResult)
    assert res.has_positive_edge is True
    assert res.ev_per_contract > 0.0
    assert res.win_probability == 0.565  # 0.55 + (0.70 - 0.60) * 0.15 = 0.565
    assert res.sentiment_adjustment == 0.0
    assert res.effective_hurdle_rate == 0.03
    assert res.rejection_reason is None


def test_ev_gate_sentiment_tailwind_boost():
    """
    Verifies that aligned news sentiment (tailwind) increases calibrated win probability and edge.
    """
    gate = BinanceEVGate(min_win_probability=0.52, min_edge_pct=0.03)
    gate.set_symbol_win_rate("BTCUSDT", 0.55)

    baseline = gate.evaluate_trade(
        symbol="BTCUSDT",
        direction="BUY",
        signal_confidence=0.65,
        stake=10.0,
    )

    boosted = gate.evaluate_trade(
        symbol="BTCUSDT",
        direction="BUY",
        signal_confidence=0.65,
        stake=10.0,
        sentiment_score=0.80,
        sentiment_confidence=0.85,
        impact_level="HIGH",
    )

    assert boosted.win_probability > baseline.win_probability
    assert boosted.probability_edge > baseline.probability_edge
    assert boosted.ev_per_contract > baseline.ev_per_contract
    assert boosted.sentiment_adjustment > 0.0
    assert boosted.has_positive_edge is True


def test_ev_gate_sentiment_headwind_penalty():
    """
    Verifies that adverse contrary news sentiment penalizes win rate and causes trade rejection.
    """
    gate = BinanceEVGate(min_win_probability=0.52, min_edge_pct=0.03)
    gate.set_symbol_win_rate("ETHUSDT", 0.55)

    penalized = gate.evaluate_trade(
        symbol="ETHUSDT",
        direction="BUY",
        signal_confidence=0.65,
        stake=10.0,
        sentiment_score=-0.70,
        sentiment_confidence=0.85,
        impact_level="HIGH",
    )

    assert penalized.sentiment_adjustment < 0.0
    assert penalized.win_probability < 0.52
    assert penalized.has_positive_edge is False
    assert penalized.rejection_reason is not None


def test_ev_gate_asymmetric_downside_penalty():
    """
    Verifies that penalty for negative alignment (0.10 weight) is twice as large
    as boost for positive alignment (0.05 weight) given identical magnitude and confidence.
    """
    gate = BinanceEVGate(
        min_win_probability=0.50,
        min_edge_pct=0.01,
        sentiment_boost_weight=0.05,
        sentiment_penalty_weight=0.10,
    )
    gate.set_symbol_win_rate("SOLUSDT", 0.55)

    pos_res = gate.evaluate_trade(
        symbol="SOLUSDT",
        direction="BUY",
        signal_confidence=0.60,
        stake=10.0,
        sentiment_score=0.60,
        sentiment_confidence=0.80,
        impact_level="MEDIUM",
    )

    neg_res = gate.evaluate_trade(
        symbol="SOLUSDT",
        direction="BUY",
        signal_confidence=0.60,
        stake=10.0,
        sentiment_score=-0.60,
        sentiment_confidence=0.80,
        impact_level="MEDIUM",
    )

    assert pos_res.sentiment_adjustment > 0.0
    assert neg_res.sentiment_adjustment < 0.0
    # Absolute penalty should be double the boost (0.10 vs 0.05)
    assert abs(neg_res.sentiment_adjustment) == pytest.approx(pos_res.sentiment_adjustment * 2.0, rel=1e-3)


def test_ev_gate_volatility_hurdle_elevation():
    """
    Verifies that volatility warning or HIGH/CRITICAL impact elevates the required hurdle edge from 3% to 5%.
    """
    gate = BinanceEVGate(min_win_probability=0.52, min_edge_pct=0.03, volatility_hurdle_premium=0.02)
    gate.set_symbol_win_rate("BNBUSDT", 0.55)

    normal_res = gate.evaluate_trade(
        symbol="BNBUSDT",
        direction="BUY",
        signal_confidence=0.60,
        stake=10.0,
        impact_level="LOW",
        volatility_warning=False,
    )
    assert normal_res.effective_hurdle_rate == 0.03

    vol_res = gate.evaluate_trade(
        symbol="BNBUSDT",
        direction="BUY",
        signal_confidence=0.60,
        stake=10.0,
        volatility_warning=True,
    )
    assert vol_res.effective_hurdle_rate == 0.05

    high_impact_res = gate.evaluate_trade(
        symbol="BNBUSDT",
        direction="BUY",
        signal_confidence=0.60,
        stake=10.0,
        impact_level="HIGH",
    )
    assert high_impact_res.effective_hurdle_rate == 0.05


def test_ev_gate_probability_clamping():
    """
    Verifies that calibrated win probability is strictly clamped between 0.35 and 0.85.
    """
    gate = BinanceEVGate()
    gate.set_symbol_win_rate("BTCUSDT", 0.85)

    # Extreme tailwind
    high_res = gate.evaluate_trade(
        symbol="BTCUSDT",
        direction="BUY",
        signal_confidence=1.0,
        stake=10.0,
        sentiment_score=1.0,
        sentiment_confidence=1.0,
        impact_level="CRITICAL",
    )
    assert high_res.win_probability <= 0.85

    # Extreme headwind
    gate.set_symbol_win_rate("BTCUSDT", 0.35)
    low_res = gate.evaluate_trade(
        symbol="BTCUSDT",
        direction="BUY",
        signal_confidence=0.0,
        stake=10.0,
        sentiment_score=-1.0,
        sentiment_confidence=1.0,
        impact_level="CRITICAL",
    )
    assert low_res.win_probability >= 0.35
