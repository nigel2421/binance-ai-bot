"""
Binance Native Paper Trade Engine for Binance AI Bot.

Simulates real Spot & Futures paper execution against live Binance market prices
including realistic lot-size normalisation, simulated order book spread/slippage,
exchange fee deduction (0.075%), and multi-factor position settlement (duration, TP/SL).
Persists all events to CryptoTradeJournal without requiring external options proposals.
"""

import time
import uuid
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Any

from src.risk.crypto_risk_manager import CryptoRiskManager, RiskDecision
from src.execution.trade_journal import CryptoTradeJournal, JournalRecord
from src.utils.telegram_notifier import TelegramNotifier
from src.strategy.crypto_adaptive_learner import CryptoAdaptiveLearner
from src.strategy.crypto_anti_spiral import CryptoAntiSpiral
from src.strategy.deepseek_crypto_advisor import DeepSeekCryptoAdvisor

logger = logging.getLogger("BINANCE_PAPER_ENGINE")


@dataclass
class BinancePaperPosition:
    record_id: str
    symbol: str
    side: str                            # "BUY" or "SELL"
    direction: str                       # "BULLISH" or "BEARISH"
    market_type: str                     # "SPOT" or "FUTURES"
    entry_price: float
    quantity: float
    stake_usd: float
    entry_commission: float
    opened_at: float
    duration_sec: int
    opportunity_score: float
    regime: str
    take_profit_price: float
    stop_loss_price: float


class BinancePaperTradeEngine:
    """
    Simulates Spot and Futures order execution directly on Binance market price feeds.
    Enhanced with Deriv-borrowed Adaptive Learner, Anti-Spiral, and DeepSeek AI analysis.
    """

    def __init__(
        self,
        risk_manager: CryptoRiskManager,
        trade_journal: CryptoTradeJournal,
        min_opportunity_score: float = 50.0,
        fee_rate: float = 0.00075,            # 0.075% Binance trading fee
        slippage_pct: float = 0.0005,         # 0.05% simulated slippage
        default_hold_duration_sec: int = 300, # 5-minute default holding duration
        telegram_notifier: Optional[TelegramNotifier] = None,
    ):
        self.risk_manager = risk_manager
        self.trade_journal = trade_journal
        self.min_opportunity_score = min_opportunity_score
        self.fee_rate = fee_rate
        self.slippage_pct = slippage_pct
        self.default_hold_duration_sec = default_hold_duration_sec
        self.telegram = telegram_notifier or TelegramNotifier()

        # Adaptive Learning & Spiral Prevention
        self.adaptive_learner = CryptoAdaptiveLearner()
        self.anti_spiral = CryptoAntiSpiral()
        self.deepseek_advisor = DeepSeekCryptoAdvisor(db_path=self.trade_journal.db_path)

        # Active open paper positions: record_id -> BinancePaperPosition
        self.open_positions: Dict[str, BinancePaperPosition] = {}

    def _log_rejection(
        self,
        symbol: str,
        direction: str,
        stage: str,
        reason: str,
        score: float = 0.0,
    ) -> JournalRecord:
        record_id = f"rej_{uuid.uuid4().hex[:8]}"
        record = JournalRecord(
            record_id=record_id,
            record_type="REJECTION",
            timestamp=time.time(),
            symbol=symbol,
            direction=direction,
            contract_type="BINANCE_SPOT",
            duration=0,
            duration_unit="m",
            stake=0.0,
            ask_price=0.0,
            payout=0.0,
            spot_entry=0.0,
            opportunity_score=score,
            status="REJECTED",
            rejection_stage=stage,
            rejection_reason=reason,
            pnl=0.0,
        )
        self.trade_journal.log_record(record)
        return record

    async def evaluate_and_execute(
        self,
        opportunity: Any,
        spot_price: float,
        live_ready: bool = True,
        market_type: str = "SPOT",
    ) -> Optional[JournalRecord]:
        """
        Evaluates opportunity against Stage 5 consensus, risk gates, and simulates execution.
        """
        symbol = str(opportunity.symbol)
        score = float(opportunity.opportunity_score)

        # 1. Resolve Direction
        if hasattr(opportunity, "consensus") and hasattr(opportunity.consensus, "direction"):
            direction = str(opportunity.consensus.direction)
        else:
            direction = str(getattr(opportunity, "direction", "NEUTRAL"))

        regime = str(getattr(opportunity, "regime", "RANGING"))

        # Gate 1: Stream Health
        if not live_ready or spot_price <= 0:
            self._log_rejection(symbol, direction, "NOT_LIVE_READY", "Market feed is not live certified or price invalid", score)
            return None

        side = "BUY" if direction == "BULLISH" else "SELL"

        # Gate 1.5: Anti-Spiral Protection (borrowed from Deriv bot — prevents loss spirals)
        allowed, as_reason = self.anti_spiral.allow(symbol, side=side)
        if not allowed:
            self._log_rejection(symbol, direction, "ANTI_SPIRAL_BLOCK", f"Anti-spiral active: {as_reason}", score)
            return None

        # Gate 2: Opportunity Score with Adaptive Reputation Adjustment
        top_strat = getattr(opportunity, "top_strategy", "Consensus") or "Consensus"
        score_adj = self.adaptive_learner.get_selection_adjustment(symbol, strategy=top_strat, direction=direction)
        effective_score = score + score_adj
        if effective_score < self.min_opportunity_score:
            self._log_rejection(
                symbol, direction, "LOW_OPPORTUNITY_SCORE",
                f"Effective score {effective_score:.1f} (raw {score:.1f}, adj {score_adj:+.1f}) < min {self.min_opportunity_score}",
                effective_score,
            )
            return None

        # Gate 3: Consensus Direction
        if direction in ("CONFLICTED", "NEUTRAL", "ABSTAIN", "NO_CONSENSUS"):
            self._log_rejection(symbol, direction, "CONFLICTED_DIRECTION", f"Consensus direction is {direction}", score)
            return None

        # Gate 4: Concurrent position per symbol
        for pos in self.open_positions.values():
            if pos.symbol == symbol:
                self._log_rejection(symbol, direction, "EXISTING_POSITION", f"Position already open for {symbol}", score)
                return None

        # Gate 5: Risk Manager Sizing & Exposure
        risk_decision: RiskDecision = self.risk_manager.evaluate_trade_risk(symbol)
        if not risk_decision.approved:
            self._log_rejection(symbol, direction, "RISK_REJECTED", risk_decision.rejection_reason or "Risk manager veto", score)
            return None

        stake_usd = float(risk_decision.position_size)
        side = "BUY" if direction == "BULLISH" else "SELL"

        # Apply simulated spread/slippage
        if side == "BUY":
            fill_price = spot_price * (1.0 + self.slippage_pct)
            tp_price = fill_price * 1.015   # +1.5% Take Profit
            sl_price = fill_price * 0.990   # -1.0% Stop Loss
        else:
            fill_price = spot_price * (1.0 - self.slippage_pct)
            tp_price = fill_price * 0.985   # -1.5% Take Profit for Short
            sl_price = fill_price * 1.010   # +1.0% Stop Loss for Short

        quantity = stake_usd / fill_price
        entry_commission = stake_usd * self.fee_rate
        record_id = f"paper_{int(time.time())}_{symbol[:5]}"

        # Record Position in In-Memory Tracker
        position = BinancePaperPosition(
            record_id=record_id,
            symbol=symbol,
            side=side,
            direction=direction,
            market_type=market_type,
            entry_price=fill_price,
            quantity=quantity,
            stake_usd=stake_usd,
            entry_commission=entry_commission,
            opened_at=time.time(),
            duration_sec=self.default_hold_duration_sec,
            opportunity_score=score,
            regime=regime,
            take_profit_price=tp_price,
            stop_loss_price=sl_price,
        )
        self.open_positions[record_id] = position

        # Register in Risk Manager
        self.risk_manager.open_positions[symbol] = {
            "record_id": record_id,
            "side": side,
            "stake": stake_usd,
            "entry_price": fill_price,
            "opened_at": time.time(),
        }

        # Persist OPEN Journal Record
        record = JournalRecord(
            record_id=record_id,
            record_type="PAPER_TRADE",
            timestamp=time.time(),
            symbol=symbol,
            direction=direction,
            contract_type=f"BINANCE_{market_type}_{side}",
            duration=self.default_hold_duration_sec // 60,
            duration_unit="m",
            stake=stake_usd,
            ask_price=stake_usd,
            payout=0.0,
            spot_entry=fill_price,
            opportunity_score=score,
            status="OPEN",
            pnl=0.0,
        )
        self.trade_journal.log_record(record)
        self.anti_spiral.note_execution(symbol, side)

        logger.info(
            f"[BINANCE_PAPER] 🟢 Executed Paper Order: {symbol} {side} ({direction}) | "
            f"Stake: ${stake_usd:.2f} | Entry: ${fill_price:.4f} | TP: ${tp_price:.4f} | SL: ${sl_price:.4f}"
        )

        if self.telegram.enabled:
            self.telegram.notify_alert(
                title=f"🟢 PAPER ORDER: {symbol} ({side})",
                message=(
                    f"Direction: {direction} | Regime: {regime}\n"
                    f"Entry Price: ${fill_price:.4f} | Stake: ${stake_usd:.2f}\n"
                    f"Score: {score:.1f} | Duration: {self.default_hold_duration_sec//60}m"
                ),
                level="INFO",
            )

        return record

    def check_and_settle_positions(
        self,
        current_spots: Dict[str, float]
    ) -> List[JournalRecord]:
        """
        Evaluates active open paper positions against current spot prices and settles
        contracts when duration expires or TP/SL is triggered.
        """
        settled_records: List[JournalRecord] = []
        now = time.time()

        for record_id, pos in list(self.open_positions.items()):
            spot = current_spots.get(pos.symbol)
            if not spot or spot <= 0:
                continue

            elapsed = now - pos.opened_at
            should_settle = False
            settle_reason = "DURATION_EXPIRED"

            # Check TP / SL triggers
            if pos.side == "BUY":
                if spot >= pos.take_profit_price:
                    should_settle = True
                    settle_reason = "TAKE_PROFIT_HIT"
                elif spot <= pos.stop_loss_price:
                    should_settle = True
                    settle_reason = "STOP_LOSS_HIT"
            else: # SELL / Short
                if spot <= pos.take_profit_price:
                    should_settle = True
                    settle_reason = "TAKE_PROFIT_HIT"
                elif spot >= pos.stop_loss_price:
                    should_settle = True
                    settle_reason = "STOP_LOSS_HIT"

            # Check duration expiry
            if elapsed >= pos.duration_sec:
                should_settle = True
                if settle_reason not in ("TAKE_PROFIT_HIT", "STOP_LOSS_HIT"):
                    settle_reason = "HOLD_DURATION_COMPLETE"

            if should_settle:
                # Calculate gross & net PnL
                if pos.side == "BUY":
                    gross_pnl = (spot - pos.entry_price) * pos.quantity
                else:
                    gross_pnl = (pos.entry_price - spot) * pos.quantity

                exit_commission = (spot * pos.quantity) * self.fee_rate
                net_pnl = gross_pnl - pos.entry_commission - exit_commission
                status = "WON" if net_pnl > 0 else "LOST"

                # Update risk manager balance and PnL
                self.risk_manager.record_pnl(net_pnl)
                self.risk_manager.open_positions.pop(pos.symbol, None)

                # Persist settled journal record
                settled_rec = JournalRecord(
                    record_id=pos.record_id,
                    record_type="PAPER_TRADE",
                    timestamp=pos.opened_at,
                    symbol=pos.symbol,
                    direction=pos.direction,
                    contract_type=f"BINANCE_{pos.market_type}_{pos.side}",
                    duration=int(elapsed // 60),
                    duration_unit="m",
                    stake=pos.stake_usd,
                    ask_price=pos.stake_usd,
                    payout=round(pos.stake_usd + net_pnl, 2) if net_pnl > 0 else 0.0,
                    spot_entry=pos.entry_price,
                    spot_exit=spot,
                    opportunity_score=pos.opportunity_score,
                    status=status,
                    pnl=round(net_pnl, 2),
                    settled_at=now,
                    rejection_reason=f"Settled: {settle_reason}",
                )
                self.trade_journal.log_record(settled_rec)
                settled_records.append(settled_rec)
                self.open_positions.pop(record_id, None)

                # Update Adaptive Learner, Anti-Spiral, and DeepSeek Advisor
                is_win = net_pnl > 0
                self.adaptive_learner.record_trade(
                    symbol=pos.symbol,
                    strategy="Consensus",
                    direction=pos.direction,
                    pnl=net_pnl,
                    is_win=is_win,
                )
                self.anti_spiral.record_outcome(pos.symbol, is_win=is_win)
                self.deepseek_advisor.record_close()

                pnl_icon = "🟢 WIN" if net_pnl > 0 else "🔴 LOSS"
                logger.info(
                    f"[BINANCE_PAPER] {pnl_icon}: {pos.symbol} {pos.side} | "
                    f"Entry: ${pos.entry_price:.4f} → Exit: ${spot:.4f} | "
                    f"Net PnL: ${net_pnl:.2f} ({settle_reason})"
                )

                if self.telegram.enabled:
                    self.telegram.notify_alert(
                        title=f"{pnl_icon}: {pos.symbol} Settled",
                        message=(
                            f"Side: {pos.side} | Reason: {settle_reason}\n"
                            f"Entry: ${pos.entry_price:.4f} → Exit: ${spot:.4f}\n"
                            f"Net PnL: ${net_pnl:+.2f} | Balance: ${self.risk_manager.balance:.2f}"
                        ),
                        level="INFO" if net_pnl > 0 else "WARNING",
                    )

        return settled_records
