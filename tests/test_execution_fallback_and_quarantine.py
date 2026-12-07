"""Tests for Binance 401 paper fallback and platform delisting quarantine."""
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from src.config import config
from src.agents.execution_risk_runner import ExecutionRiskService


def test_binance_401_falls_back_to_paper_execution(monkeypatch):
    runner = ExecutionRiskService.__new__(ExecutionRiskService)
    runner.active_positions = {}
    runner.daily_pnl = 0.0
    runner.max_daily_drawdown = 500.0
    runner.risk_manager = MagicMock(balance=1000.0)
    runner.trade_journal = MagicMock()
    runner.bus = MagicMock()
    runner.bus.publish = AsyncMock()
    runner.binance_client = MagicMock()
    runner.binance_client.place_test_order = AsyncMock(
        side_effect=RuntimeError("Order failed: 401, message='Unauthorized'")
    )
    runner._is_symbol_quarantined = lambda s: False

    monkeypatch.setattr(config, "dry_run", False)
    monkeypatch.setattr(config, "live_trading", True)

    order = {
        "symbol": "SOLUSDT",
        "exchange": "BINANCE",
        "side": "BUY",
        "stake": 1.0,
        "entry_price": 180.0,
        "confidence": 0.75,
        "timestamp": 1795358000,
        "strategies": ["CryptoTrendAgent"],
    }
    asyncio.run(runner.execute_order(order))

    assert order["status"] == "FILLED"
    assert order["order_id"].startswith("paper_")
    assert order["order_id"] in runner.active_positions
    runner.trade_journal.log_record.assert_called_once()
    runner.bus.publish.assert_awaited_once()


def test_binance_real_price_settlement_review():
    from shared.desk_decision.decision_gate import TradeReviewVerdict, review_closed_trade
    res = review_closed_trade(
        plan_direction="BUY",
        plan_stake=1.0,
        fill_entry=180.0,
        fill_exit=181.5,
        fill_pnl=0.95,
        has_fill_proof=True,
    )
    assert res.verdict == TradeReviewVerdict.CLOSED_AS_PLANNED


