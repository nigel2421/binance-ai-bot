"""
Unit tests for CryptoAntiSpiral in Binance AI Bot (src.strategy.crypto_anti_spiral).
"""
import time
import pytest

from src.strategy.crypto_anti_spiral import CryptoAntiSpiral


def test_crypto_anti_spiral_initial_state():
    anti = CryptoAntiSpiral(
        symbol_loss_limit=2,
        symbol_cooldown_sec=1800,
        global_loss_limit=3,
        global_cooldown_sec=2700,
        min_trade_interval_sec=900,
    )
    allowed, reason = anti.allow("BTCUSDT", "BUY")
    assert allowed is True
    assert reason == "OK"


def test_crypto_anti_spiral_symbol_cooldown_on_losses():
    anti = CryptoAntiSpiral(
        symbol_loss_limit=2,
        symbol_cooldown_sec=1800,
        global_loss_limit=5,
    )

    # 1st loss on BTC
    anti.record_outcome("BTCUSDT", is_win=False)
    allowed, _ = anti.allow("BTCUSDT", "BUY")
    assert allowed is True

    # 2nd loss on BTC -> triggers symbol cooldown
    anti.record_outcome("BTCUSDT", is_win=False)
    allowed, reason = anti.allow("BTCUSDT", "BUY")
    assert allowed is False
    assert "anti_spiral_cooldown" in reason

    # Different coin (ETH) should still be allowed
    allowed_eth, _ = anti.allow("ETHUSDT", "BUY")
    assert allowed_eth is True


def test_crypto_anti_spiral_global_regime_lock():
    anti = CryptoAntiSpiral(
        symbol_loss_limit=5,
        global_loss_limit=3,
        global_cooldown_sec=2700,
    )

    # 3 consecutive losses across different coins
    anti.record_outcome("BTCUSDT", is_win=False)
    anti.record_outcome("ETHUSDT", is_win=False)
    anti.record_outcome("SOLUSDT", is_win=False)

    # All coins should be blocked by global lock
    allowed_btc, reason_btc = anti.allow("BTCUSDT", "BUY")
    assert allowed_btc is False
    assert "global_anti_spiral_lock" in reason_btc

    allowed_bnb, reason_bnb = anti.allow("BNBUSDT", "BUY")
    assert allowed_bnb is False
    assert "global_anti_spiral_lock" in reason_bnb


def test_crypto_anti_spiral_win_resets_streak():
    anti = CryptoAntiSpiral(
        symbol_loss_limit=2,
        global_loss_limit=3,
    )

    anti.record_outcome("BTCUSDT", is_win=False)
    assert anti._symbol_streak["BTCUSDT"] == 1
    assert anti._global_streak == 1

    # Win resets streaks
    anti.record_outcome("BTCUSDT", is_win=True)
    assert anti._symbol_streak["BTCUSDT"] == 0
    assert anti._global_streak == 0


def test_crypto_anti_spiral_same_side_interval():
    anti = CryptoAntiSpiral(
        min_trade_interval_sec=60,
    )

    anti.note_execution("BTCUSDT", "BUY")

    # Immediate second BUY on same symbol should be blocked
    allowed, reason = anti.allow("BTCUSDT", "BUY")
    assert allowed is False
    assert "interval_block" in reason

    # SELL on same symbol should be allowed
    allowed_sell, reason_sell = anti.allow("BTCUSDT", "SELL")
    assert allowed_sell is True
    assert reason_sell == "OK"
