"""
Unit tests verifying dynamic balance tracking and Telegram balance reporting.
"""

import pytest
from unittest.mock import MagicMock, patch
from src.execution.trade_journal import CryptoTradeJournal, JournalRecord
from src.agents.analytics_runner import AnalyticsLearningService
from src.utils.telegram_notifier import TelegramNotifier


def test_telegram_message_contains_balance_when_provided():
    notifier = TelegramNotifier(bot_token="test_tok", chat_id="123")
    
    with patch.object(notifier, "send_message") as mock_send:
        notifier.notify_paper_trade(
            record_id="rec_01",
            symbol="BTCUSDT",
            direction="BUY",
            contract_type="CALL",
            stake=10.0,
            payout=19.5,
            score=80.0,
            ev=1.5,
            balance=1050.25
        )
        assert mock_send.called
        msg = mock_send.call_args[0][0]
        assert "Account Balance:" in msg
        assert "$1,050.25" in msg

    with patch.object(notifier, "send_message") as mock_send:
        notifier.notify_settlement(
            record_id="rec_01",
            symbol="BTCUSDT",
            status="WON",
            pnl=9.5,
            spot_entry=60000.0,
            spot_exit=60100.0,
            balance=1059.75
        )
        assert mock_send.called
        msg = mock_send.call_args[0][0]
        assert "Account Balance:" in msg
        assert "$1,059.75" in msg


def test_crypto_trade_journal_record_evaluation_alias(tmp_path):
    db_file = str(tmp_path / "test_journal.db")
    journal = CryptoTradeJournal(db_file)
    rec = JournalRecord(
        record_id="test_01",
        record_type="PAPER_TRADE",
        timestamp=1000.0,
        symbol="BTCUSDT",
        direction="BUY",
        contract_type="CALL",
        duration=1,
        duration_unit="m",
        stake=10.0,
        ask_price=50000.0,
        payout=19.5,
        spot_entry=50000.0,
        pnl=9.5,
        status="WON"
    )
    # Should not raise AttributeError
    journal.record_evaluation(rec)
    summary = journal.get_summary()
    assert summary["total_paper_pnl"] == 9.5


@pytest.mark.asyncio
async def test_analytics_runner_balance_updates_with_trades():
    service = AnalyticsLearningService()
    service.initial_balance = 1000.0
    service.current_balance = 1000.0
    
    # 1. Trade executes with balance in payload
    await service.handle_order_executed({"symbol": "BTCUSDT", "side": "BUY", "stake": 10.0, "balance": 1000.0})
    assert service.get_current_balance() == 1000.0

    # 2. Trade closes with winning PnL
    await service.handle_order_closed({
        "symbol": "BTCUSDT",
        "pnl": 9.50,
        "status": "WON",
        "strategies": ["CryptoTrendAgent"],
        "balance": 1009.50
    })
    assert service.get_current_balance() == 1009.50

    # 3. Trade closes without explicit balance field (falls back to current_balance + pnl)
    await service.handle_order_closed({
        "symbol": "ETHUSDT",
        "pnl": -10.00,
        "status": "LOST",
        "strategies": ["CryptoBreakoutAgent"]
    })
    assert service.get_current_balance() == 999.50
