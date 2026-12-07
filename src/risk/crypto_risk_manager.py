"""
Crypto Risk Manager & Conservative Position Sizing for Deriv Crypto AI Bot Stage 6.

Enforces conservative fixed-fractional position sizing (1-2% paper balance risk per position),
correlation exposure caps, maximum concurrent position limits, daily loss limits, and drawdown halts.
VETO authority over trade proposals.
Incorporates news-based sizing buffers, symbol event quarantine, and risk-off portfolio halts.
Strictly NO Kelly sizing, NO Martingale, NO doubling after losses.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
import logging
import time
import pandas as pd

logger = logging.getLogger("CRYPTO_RISK_MANAGER")


@dataclass
class RiskDecision:
    approved: bool
    position_size: float                       # Stake in USD
    risk_halt: bool = False
    rejection_reason: Optional[str] = None


class FixedFractionalPositionSizer:
    """
    Calculates conservative position stake as a fixed fraction of paper balance.
    """

    @staticmethod
    def calculate_stake(
        balance: float,
        risk_pct: float = 0.015,
        min_stake: float = 1.0,
        max_stake: float = 100.0,
    ) -> float:
        if balance <= 0:
            return 0.0
        stake = balance * risk_pct
        if stake < min_stake:
            stake = min_stake
        if stake > max_stake:
            stake = max_stake
        return round(stake, 2)


class CryptoRiskManager:
    """
    Risk manager with VETO authority enforcing paper trading exposure limits.
    """

    def __init__(
        self,
        initial_balance: float = 1000.0,
        max_risk_per_trade_pct: float = 0.015,   # 1.5% default risk
        max_open_positions: int = 3,
        max_correlated_positions: int = 2,
        correlation_threshold: float = 0.70,
        max_daily_loss_pct: float = 0.05,        # 5% daily loss halt
        max_drawdown_pct: float = 0.10,          # 10% peak-to-trough drawdown halt
        min_stake: float = 1.0,
        max_stake: float = 100.0,
        quarantine_cooldown_sec: float = 1800.0,
        standard_stake: Optional[float] = None,
        balance: Optional[float] = None,
        **kwargs: Any,
    ):
        if balance is not None:
            initial_balance = float(balance)
        self.balance = initial_balance
        self.peak_balance = initial_balance
        self.daily_starting_balance = initial_balance
        self.realized_pnl_today = 0.0

        if standard_stake is not None:
            self.standard_stake = float(standard_stake)
            self.max_risk_per_trade_pct = self.standard_stake / max(1.0, initial_balance)
        else:
            self.standard_stake = round(initial_balance * max_risk_per_trade_pct, 2)

        self.max_risk_per_trade_pct = max_risk_per_trade_pct
        self.max_open_positions = max_open_positions
        self.max_correlated_positions = max_correlated_positions
        self.correlation_threshold = correlation_threshold
        self.max_daily_loss_pct = max_daily_loss_pct
        self.max_drawdown_pct = max_drawdown_pct
        self.min_stake = min_stake
        self.max_stake = max_stake

        self.open_positions: Dict[str, Dict[str, Any]] = {}
        self.risk_halt: bool = False
        self.halt_reason: Optional[str] = None

        self.quarantined_symbols: Dict[str, float] = {}  # symbol -> expire_timestamp
        self.quarantine_cooldown_sec = quarantine_cooldown_sec

    def update_balance(self, new_balance: float) -> None:
        self.balance = new_balance
        if self.balance > self.peak_balance:
            self.peak_balance = self.balance
        self._check_halt_conditions()

    def record_pnl(self, pnl: float) -> None:
        self.balance += pnl
        self.realized_pnl_today += pnl
        if self.balance > self.peak_balance:
            self.peak_balance = self.balance
        self._check_halt_conditions()

    def reset_daily_metrics(self) -> None:
        self.daily_starting_balance = self.balance
        self.realized_pnl_today = 0.0
        if not self.risk_halt or self.halt_reason == "DAILY_LOSS_LIMIT":
            self.risk_halt = False
            self.halt_reason = None

    def quarantine_symbol(
        self,
        symbol: str,
        reason: str = "news",
        duration_sec: Optional[float] = None,
        minutes: Optional[int] = None,
    ) -> None:
        """Quarantines a specific symbol from trading due to targeted event risk."""
        if minutes is not None and duration_sec is None:
            duration_sec = float(minutes * 60)
        duration = duration_sec or self.quarantine_cooldown_sec
        expire_at = time.time() + duration
        self.quarantined_symbols[symbol] = expire_at
        logger.warning(f"[RISK_MANAGER] Quarantined {symbol} for {duration:.0f}s. Reason: {reason}")

    @property
    def _quarantines(self) -> Dict[str, Any]:
        return self.quarantined_symbols

    def is_quarantined(self, symbol: str) -> bool:
        """Alias for is_symbol_quarantined."""
        return self.is_symbol_quarantined(symbol)

    def quarantine_portfolio(self, reason: str, duration_sec: Optional[float] = None) -> None:
        """Triggers full portfolio risk halt due to severe market-wide event."""
        self.risk_halt = True
        self.halt_reason = f"NEWS_RISK_HALT: {reason}"
        logger.critical(f"[RISK_MANAGER] Full portfolio quarantined! {self.halt_reason}")

    def is_symbol_quarantined(self, symbol: str) -> bool:
        """Checks if symbol is currently under news quarantine."""
        now = time.time()
        expire_at = self.quarantined_symbols.get(symbol)
        if expire_at is not None:
            if hasattr(expire_at, "timestamp"):
                expire_ts = expire_at.timestamp()
            else:
                expire_ts = float(expire_at)
            if now < expire_ts:
                return True
            else:
                del self.quarantined_symbols[symbol]
        return False

    def calculate_news_sizing_multiplier(self, news_signal: Optional[Dict[str, Any]] = None) -> float:
        """Calculates position sizing buffer multiplier based on news impact and volatility."""
        if not news_signal:
            return 1.0

        impact = str(news_signal.get("impact_level", "LOW")).upper()
        vol_warn = bool(news_signal.get("volatility_warning", False))

        if impact == "CRITICAL":
            return 0.25
        elif impact == "HIGH" or vol_warn:
            return 0.50
        elif impact == "MEDIUM":
            return 0.80
        return 1.0

    def _check_halt_conditions(self) -> None:
        # Check daily loss limit
        if self.realized_pnl_today <= - (self.daily_starting_balance * self.max_daily_loss_pct):
            self.risk_halt = True
            self.halt_reason = f"DAILY_LOSS_LIMIT: Realized daily loss ${abs(self.realized_pnl_today):.2f} exceeded {self.max_daily_loss_pct*100}% limit"
            logger.warning(f"[RISK_MANAGER] {self.halt_reason}")

        # Check max drawdown limit
        drawdown_pct = (self.peak_balance - self.balance) / self.peak_balance if self.peak_balance > 0 else 0.0
        if drawdown_pct >= self.max_drawdown_pct:
            self.risk_halt = True
            self.halt_reason = f"MAX_DRAWDOWN_LIMIT: Drawdown {drawdown_pct*100:.2f}% exceeded {self.max_drawdown_pct*100}% limit"
            logger.warning(f"[RISK_MANAGER] {self.halt_reason}")

    def evaluate_trade_risk(
        self,
        symbol: str,
        correlation_matrix: Optional[pd.DataFrame] = None,
        news_signal: Optional[Dict[str, Any]] = None,
        impact_level: Optional[Any] = None,
        portfolio_balance: Optional[float] = None,
        drawdown_pct: Optional[float] = None,
        **kwargs: Any,
    ) -> RiskDecision:
        """
        Evaluates whether a trade proposal should be approved or vetoed.
        Enforces position limits, correlation caps, symbol news quarantines,
        portfolio risk-off halts, and dynamic news sizing buffers.
        """
        if portfolio_balance is not None:
            self.balance = float(portfolio_balance)

        if self.balance <= 0:
            return RiskDecision(
                approved=False,
                position_size=0.0,
                rejection_reason="INSUFFICIENT_FUNDS: Balance is zero or negative",
            )

        if drawdown_pct is not None and drawdown_pct >= self.max_drawdown_pct:
            self.risk_halt = True
            self.halt_reason = f"MAX_DRAWDOWN_LIMIT: {drawdown_pct*100:.2f}%"

        if impact_level is not None:
            imp_str = impact_level.value if hasattr(impact_level, "value") else str(impact_level)
            if imp_str == "CRITICAL" and not self.risk_halt:
                self.quarantine_symbol(symbol, reason="Critical news risk", duration_sec=1800.0)
                return RiskDecision(
                    approved=False,
                    position_size=0.0,
                    rejection_reason="CRITICAL_NEWS_QUARANTINE",
                )
            if news_signal is None:
                news_signal = {"impact_level": imp_str}
            else:
                news_signal.setdefault("impact_level", imp_str)

        self._check_halt_conditions()

        if self.risk_halt:
            return RiskDecision(
                approved=False,
                position_size=0.0,
                risk_halt=True,
                rejection_reason=f"PAPER_RISK_HALT active: {self.halt_reason}",
            )

        # 0. Check symbol news quarantine
        if self.is_symbol_quarantined(symbol):
            return RiskDecision(
                approved=False,
                position_size=0.0,
                rejection_reason=f"SYMBOL_QUARANTINED: {symbol} is in news quarantine",
            )

        # 1. Check incoming news event triggers
        if news_signal:
            bias = str(news_signal.get("actionable_bias", "")).upper()
            vol_warn = bool(news_signal.get("volatility_warning", False))
            impact = str(news_signal.get("impact_level", "")).upper()

            if bias == "RISK_OFF_HALT":
                self.quarantine_portfolio(reason=f"Extreme risk-off news on {symbol}")
                return RiskDecision(
                    approved=False,
                    position_size=0.0,
                    risk_halt=True,
                    rejection_reason="NEWS_RISK_OFF_HALT",
                )

            if vol_warn and impact == "CRITICAL":
                self.quarantine_symbol(symbol, reason="Critical volatility warning burst", duration_sec=1800.0)
                return RiskDecision(
                    approved=False,
                    position_size=0.0,
                    rejection_reason=f"CRITICAL_VOLATILITY_QUARANTINE on {symbol}",
                )

        # 2. Check max open positions
        if len(self.open_positions) >= self.max_open_positions:
            return RiskDecision(
                approved=False,
                position_size=0.0,
                rejection_reason=f"Max open positions reached ({len(self.open_positions)}/{self.max_open_positions})",
            )

        # 3. Check position already open on symbol
        if symbol in self.open_positions:
            return RiskDecision(
                approved=False,
                position_size=0.0,
                rejection_reason=f"Position already active on {symbol}",
            )

        # 4. Check correlation exposure
        if correlation_matrix is not None and not correlation_matrix.empty and symbol in correlation_matrix.columns:
            correlated_count = 0
            for open_sym in self.open_positions:
                if open_sym in correlation_matrix.columns:
                    corr_val = float(correlation_matrix.loc[symbol, open_sym])
                    if abs(corr_val) >= self.correlation_threshold:
                        correlated_count += 1
            if correlated_count >= self.max_correlated_positions:
                return RiskDecision(
                    approved=False,
                    position_size=0.0,
                    rejection_reason=f"Correlation exposure limit reached for {symbol} ({correlated_count} correlated open positions >= threshold {self.correlation_threshold})",
                )

        # 5. Calculate position stake with news sizing buffer
        base_stake = FixedFractionalPositionSizer.calculate_stake(
            balance=self.balance,
            risk_pct=self.max_risk_per_trade_pct,
            min_stake=self.min_stake,
            max_stake=self.max_stake,
        )

        buffer_mult = self.calculate_news_sizing_multiplier(news_signal)
        buffered_stake = round(max(base_stake * buffer_mult, self.min_stake), 2)

        if buffered_stake <= 0.0 or buffered_stake > self.balance:
            return RiskDecision(
                approved=False,
                position_size=0.0,
                rejection_reason=f"Invalid calculated stake (${buffered_stake:.2f} for balance ${self.balance:.2f})",
            )

        return RiskDecision(
            approved=True,
            position_size=buffered_stake,
            risk_halt=False,
        )
