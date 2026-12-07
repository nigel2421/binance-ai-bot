"""
SQLAlchemy ORM Data Models for Postgres/TimescaleDB.
"""

from datetime import datetime
import uuid
from sqlalchemy import Column, String, Numeric, Boolean, Integer, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.types import JSON
from src.common.database import Base

class MarketCandleModel(Base):
    __tablename__ = "market_candles"

    time = Column(DateTime(timezone=True), primary_key=True)
    symbol = Column(String(32), primary_key=True)
    exchange = Column(String(16), primary_key=True)
    timeframe = Column(String(8), primary_key=True)
    open = Column(Numeric(18, 8), nullable=False)
    high = Column(Numeric(18, 8), nullable=False)
    low = Column(Numeric(18, 8), nullable=False)
    close = Column(Numeric(18, 8), nullable=False)
    volume = Column(Numeric(24, 8), nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class StrategyModel(Base):
    __tablename__ = "strategies"

    strategy_id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    exchange = Column(String(16), nullable=False)
    is_active = Column(Boolean, default=True)
    confidence_weight = Column(Numeric(5, 4), default=1.0)
    win_rate = Column(Numeric(5, 2), default=0.0)
    total_trades = Column(Integer, default=0)
    profit_factor = Column(Numeric(8, 4), default=1.0)
    max_drawdown_pct = Column(Numeric(5, 2), default=0.0)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)


class TradeSignalModel(Base):
    __tablename__ = "trade_signals"

    signal_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    strategy_id = Column(String(64), ForeignKey("strategies.strategy_id"))
    symbol = Column(String(32), nullable=False)
    exchange = Column(String(16), nullable=False)
    action = Column(String(8), nullable=False)
    entry_price = Column(Numeric(18, 8), nullable=False)
    suggested_stop_loss = Column(Numeric(18, 8))
    suggested_take_profit = Column(Numeric(18, 8))
    confidence_score = Column(Numeric(5, 4), nullable=False)
    indicators = Column(JSON, default=dict)
    status = Column(String(16), default="PENDING")


class OrderModel(Base):
    __tablename__ = "orders"

    order_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_id = Column(UUID(as_uuid=True), ForeignKey("trade_signals.signal_id"), nullable=True)
    exchange_order_id = Column(String(128))
    exchange = Column(String(16), nullable=False)
    symbol = Column(String(32), nullable=False)
    side = Column(String(8), nullable=False)
    order_type = Column(String(16), nullable=False)
    quantity = Column(Numeric(18, 8), nullable=False)
    filled_price = Column(Numeric(18, 8))
    stop_loss = Column(Numeric(18, 8))
    take_profit = Column(Numeric(18, 8))
    realized_pnl = Column(Numeric(18, 8), default=0.0)
    fee_cost = Column(Numeric(18, 8), default=0.0)
    status = Column(String(20), nullable=False, default="NEW")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    closed_at = Column(DateTime(timezone=True), nullable=True)


class LearningJournalModel(Base):
    __tablename__ = "learning_journal"

    log_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id = Column(UUID(as_uuid=True), ForeignKey("orders.order_id"), nullable=True)
    strategy_id = Column(String(64), ForeignKey("strategies.strategy_id"))
    market_regime = Column(String(32))
    exit_reason = Column(String(32))
    loss_pattern_detected = Column(String(128))
    weight_adjustment = Column(Numeric(6, 4))
    analyzed_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class SystemHeartbeatModel(Base):
    __tablename__ = "system_heartbeats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_name = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False)
    ram_usage_mb = Column(Numeric(8, 2))
    cpu_percent = Column(Numeric(5, 2))
    payload = Column(JSON, default=dict)
    timestamp = Column(DateTime(timezone=True), default=datetime.utcnow)
