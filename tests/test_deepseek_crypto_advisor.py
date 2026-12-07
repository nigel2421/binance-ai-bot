"""
Unit tests for DeepSeekCryptoAdvisor in Binance AI Bot (src.strategy.deepseek_crypto_advisor).
"""
import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from src.strategy.deepseek_crypto_advisor import DeepSeekCryptoAdvisor


@pytest.fixture
def mock_db(tmp_path: Path):
    db_file = tmp_path / "trade_journal.db"
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS journal_records (
            symbol TEXT,
            direction TEXT,
            contract_type TEXT,
            stake REAL,
            payout REAL,
            spot_entry REAL,
            spot_exit REAL,
            opportunity_score REAL,
            status TEXT,
            pnl REAL,
            settled_at TEXT,
            timestamp REAL
        )
    """)
    # Seed 10 trades
    for i in range(10):
        cur.execute(
            "INSERT INTO journal_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "BTCUSDT" if i % 2 == 0 else "ETHUSDT",
                "BUY",
                "SPOT",
                100.0,
                110.0 if i < 6 else 0.0,
                50000.0,
                51000.0 if i < 6 else 49000.0,
                75.0,
                "WON" if i < 6 else "LOST",
                10.0 if i < 6 else -15.0,
                "2026-10-31T12:00:00Z",
                1700000000.0 + i * 60,
            ),
        )
    conn.commit()
    conn.close()
    return str(db_file)


def test_deepseek_crypto_advisor_initialization(mock_db, tmp_path: Path):
    rep_path = tmp_path / "report.json"
    st_path = tmp_path / "state.json"

    advisor = DeepSeekCryptoAdvisor(
        db_path=mock_db,
        report_path=rep_path,
        state_path=st_path,
    )

    assert advisor.db_path == mock_db
    assert advisor.report_path == rep_path
    assert advisor.state_path == st_path


def test_deepseek_crypto_advisor_load_and_summarize(mock_db, tmp_path: Path):
    advisor = DeepSeekCryptoAdvisor(
        db_path=mock_db,
        report_path=tmp_path / "report.json",
        state_path=tmp_path / "state.json",
    )

    trades = advisor._load_recent_trades(limit=10)
    assert len(trades) == 10
    assert any(t["symbol"] == "BTCUSDT" for t in trades)

    summary = advisor._summarize_trades(trades)
    assert summary["total_trades"] == 10
    assert summary["wins"] == 6
    assert summary["losses"] == 4
    assert summary["win_rate"] == 60.0


def test_deepseek_crypto_advisor_run_analysis_mocked(mock_db, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "mock_key_12345")
    monkeypatch.setenv("DEEPSEEK_ENABLED", "true")

    advisor = DeepSeekCryptoAdvisor(
        db_path=mock_db,
        report_path=tmp_path / "report.json",
        state_path=tmp_path / "state.json",
    )

    fake_recommendation = {
        "portfolio_health": "HEALTHY",
        "win_rate": 60.0,
        "summary": "Solid momentum on BTCUSDT.",
        "ban_symbols": [],
        "boost_symbols": ["BTCUSDT"],
        "ban_strategies": [],
        "score_threshold_recommendation": 68.0,
        "actionable_hints": ["Prioritize breakout when volume expands."],
    }

    with patch.object(advisor, "_call_deepseek", return_value=fake_recommendation):
        report = advisor.run_analysis()

        assert report is not None
        assert report["recommendation"]["portfolio_health"] == "HEALTHY"
        assert report["recommendation"]["boost_symbols"] == ["BTCUSDT"]
        assert advisor.report_path.is_file()
