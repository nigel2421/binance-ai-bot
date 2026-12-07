"""
Unit tests for CryptoRiskManager news sizing buffers, symbol quarantine,
and portfolio risk-off halt functionality.
"""

import time
import pytest
from src.risk.crypto_risk_manager import CryptoRiskManager, RiskDecision


def test_risk_manager_sizing_buffer_high_impact():
    """
    Verifies position stake reduces by 50% (0.50x multiplier) on HIGH impact news.
    """
    rm = CryptoRiskManager(initial_balance=1000.0, max_risk_per_trade_pct=0.02)
    # Baseline stake: 1000 * 0.02 = 20.00
    base_decision = rm.evaluate_trade_risk("BTCUSDT")
    assert base_decision.approved is True
    assert base_decision.position_size == 20.00

    news_signal = {"impact_level": "HIGH", "sentiment_score": 0.50}
    buffered_decision = rm.evaluate_trade_risk("BTCUSDT", news_signal=news_signal)
    assert buffered_decision.approved is True
    assert buffered_decision.position_size == 10.00  # 20.00 * 0.50 = 10.00


def test_risk_manager_sizing_buffer_critical_impact():
    """
    Verifies position stake reduces by 75% (0.25x multiplier) on CRITICAL impact news.
    """
    rm = CryptoRiskManager(initial_balance=1000.0, max_risk_per_trade_pct=0.02)
    news_signal = {"impact_level": "CRITICAL", "sentiment_score": -0.40}
    buffered_decision = rm.evaluate_trade_risk("ETHUSDT", news_signal=news_signal)
    assert buffered_decision.approved is True
    assert buffered_decision.position_size == 5.00  # 20.00 * 0.25 = 5.00


def test_risk_manager_sizing_buffer_medium_impact():
    """
    Verifies position stake reduces by 20% (0.80x multiplier) on MEDIUM impact news.
    """
    rm = CryptoRiskManager(initial_balance=1000.0, max_risk_per_trade_pct=0.02)
    news_signal = {"impact_level": "MEDIUM", "sentiment_score": 0.30}
    buffered_decision = rm.evaluate_trade_risk("SOLUSDT", news_signal=news_signal)
    assert buffered_decision.approved is True
    assert buffered_decision.position_size == 16.00  # 20.00 * 0.80 = 16.00


def test_risk_manager_volatility_warning_buffer():
    """
    Verifies position stake reduces to 0.50x on active volatility warning.
    """
    rm = CryptoRiskManager(initial_balance=1000.0, max_risk_per_trade_pct=0.02)
    news_signal = {"impact_level": "LOW", "volatility_warning": True}
    buffered_decision = rm.evaluate_trade_risk("BTCUSDT", news_signal=news_signal)
    assert buffered_decision.approved is True
    assert buffered_decision.position_size == 10.00  # 20.00 * 0.50 = 10.00


def test_risk_manager_risk_off_halt_portfolio():
    """
    Verifies actionable_bias == 'RISK_OFF_HALT' triggers a full portfolio risk halt.
    """
    rm = CryptoRiskManager(initial_balance=1000.0)
    assert rm.risk_halt is False

    news_signal = {
        "actionable_bias": "RISK_OFF_HALT",
        "impact_level": "CRITICAL",
        "title": "Emergency Regulatory Shutdown",
    }
    decision = rm.evaluate_trade_risk("BTCUSDT", news_signal=news_signal)

    assert decision.approved is False
    assert decision.risk_halt is True
    assert "NEWS_RISK_OFF_HALT" in decision.rejection_reason
    assert rm.risk_halt is True
    assert "NEWS_RISK_HALT" in rm.halt_reason

    # Subsequent trade on different symbol must also be blocked due to portfolio halt
    subsequent = rm.evaluate_trade_risk("ETHUSDT")
    assert subsequent.approved is False
    assert subsequent.risk_halt is True


def test_risk_manager_symbol_quarantine():
    """
    Verifies symbol-level quarantine blocks target symbol while allowing other symbols.
    """
    rm = CryptoRiskManager(initial_balance=1000.0)
    rm.quarantine_symbol("SOLUSDT", reason="Network outage report", duration_sec=600.0)

    # SOL should be quarantined and rejected
    sol_dec = rm.evaluate_trade_risk("SOLUSDT")
    assert sol_dec.approved is False
    assert "SYMBOL_QUARANTINED" in sol_dec.rejection_reason

    # BTC should be unaffected and approved
    btc_dec = rm.evaluate_trade_risk("BTCUSDT")
    assert btc_dec.approved is True
    assert btc_dec.position_size > 0.0


def test_risk_manager_quarantine_auto_expiration():
    """
    Verifies that quarantined symbols automatically unblock after expiration duration.
    """
    rm = CryptoRiskManager(initial_balance=1000.0)
    # Quarantine with extremely short duration (0.05 seconds)
    rm.quarantine_symbol("ADAUSDT", reason="Transient flash crash", duration_sec=0.05)

    assert rm.is_symbol_quarantined("ADAUSDT") is True

    # Sleep slightly past expiration
    time.sleep(0.06)

    assert rm.is_symbol_quarantined("ADAUSDT") is False
    dec = rm.evaluate_trade_risk("ADAUSDT")
    assert dec.approved is True
