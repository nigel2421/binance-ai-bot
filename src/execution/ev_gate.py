"""
Binance & Crypto Expected Value (EV) Gate.
Enforces that every executed trade carries statistically positive expectancy
after accounting for slippage and exchange fees.
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional

logger = logging.getLogger("EV_GATE")


@dataclass
class EVEvaluationResult:
    ev_per_contract: float = 0.0        # Expected value in USD per trade
    win_probability: float = 0.50       # Calibrated P(win)
    payout_ratio: float = 0.95          # Adjusted profit / loss ratio
    probability_edge: float = 0.0       # Edge over breakeven (calibrated_p - breakeven_p)
    has_positive_edge: bool = True      # True if trade passes mathematical EV gate
    rejection_reason: Optional[str] = None
    sentiment_adjustment: float = 0.0       # Calibrated win rate shift from sentiment
    effective_hurdle_rate: float = 0.03     # Minimum edge required for this trade


class BinanceEVGate:
    """
    Mathematical Expected Value Gate for Crypto Trading.
    Computes EV = P(win) * net_profit - P(loss) * net_loss.
    Rejects signals where the edge does not exceed minimum safety margins.
    Calibrates win probability with news sentiment tailwinds/headwinds,
    applies asymmetric downside loss aversion, and elevates volatility hurdle rate.
    """

    def __init__(
        self,
        min_win_probability: float = 0.52,
        min_edge_pct: float = 0.03,
        sentiment_boost_weight: float = 0.05,
        sentiment_penalty_weight: float = 0.10,
        volatility_hurdle_premium: float = 0.02,
    ):
        self.min_win_probability = min_win_probability
        self.min_edge_pct = min_edge_pct
        self.sentiment_boost_weight = sentiment_boost_weight
        self.sentiment_penalty_weight = sentiment_penalty_weight
        self.volatility_hurdle_premium = volatility_hurdle_premium
        self.probability_cache: Dict[str, float] = {}

    def set_symbol_win_rate(self, symbol: str, win_rate: float):
        """Update empirical win rate from closed-loop trade journal history."""
        self.probability_cache[symbol] = max(min(win_rate, 0.85), 0.35)

    def evaluate_trade(
        self,
        symbol: str,
        direction: str = "BUY",
        signal_confidence: Optional[float] = None,
        stake: float = 10.0,
        payout_multiplier: float = 1.95,
        slippage_fee_pct: float = 0.015,
        sentiment_score: Optional[float] = None,
        sentiment_confidence: Optional[float] = None,
        impact_level: Optional[str] = None,
        volatility_warning: bool = False,
        confidence: Optional[float] = None,
        side: Optional[str] = None,
        **kwargs: Any,
    ) -> EVEvaluationResult:
        """
        Evaluates trade setup for mathematical expectancy with optional news sentiment calibration.
        """
        eff_side = str(side or direction or "BUY").upper()
        eff_conf = signal_confidence if signal_confidence is not None else (confidence if confidence is not None else 0.50)

        if stake <= 0.0:
            return EVEvaluationResult(
                has_positive_edge=False,
                win_probability=0.0,
                payout_ratio=round(payout_multiplier - 1.0, 3),
                ev_per_contract=0.0,
                probability_edge=0.0,
                rejection_reason="INVALID_STAKE",
            )

        if sentiment_score is not None and sentiment_confidence is None:
            sentiment_confidence = 0.80

        # Baseline empirical win rate for symbol (default: 55% observed empirical)
        base_win_rate = self.probability_cache.get(symbol, 0.55)

        # Calibrated win rate influenced by signal confidence
        # High confidence (0.80) -> +3.0% boost, Low confidence (0.60) -> base
        confidence_delta = eff_conf - 0.60
        calibrated_p_win = base_win_rate + (confidence_delta * 0.15)

        # Sentiment calibration with asymmetric downside loss aversion
        sentiment_adj = 0.0
        if sentiment_score is not None and sentiment_confidence is not None:
            is_buy = eff_side in ("BUY", "CALL", "BULLISH", "LONG")
            dir_sign = 1.0 if is_buy else -1.0
            aligned_sentiment = sentiment_score * dir_sign

            impact_mult = {
                "LOW": 0.5,
                "MEDIUM": 1.0,
                "HIGH": 1.5,
                "CRITICAL": 2.0,
            }.get((impact_level or "MEDIUM").upper(), 1.0)

            if aligned_sentiment >= 0.0:
                # Tailwind boost
                sentiment_adj = aligned_sentiment * sentiment_confidence * self.sentiment_boost_weight * impact_mult
            else:
                # Adverse headwind penalty (asymmetric loss aversion)
                sentiment_adj = aligned_sentiment * sentiment_confidence * self.sentiment_penalty_weight * impact_mult

            calibrated_p_win += sentiment_adj

        calibrated_p_win = max(min(calibrated_p_win, 0.85), 0.35)

        # Volatility hurdle rate elevation
        effective_hurdle = self.min_edge_pct
        if volatility_warning or (impact_level and impact_level.upper() in ("HIGH", "CRITICAL")):
            effective_hurdle += self.volatility_hurdle_premium

        # Fee and slippage adjusted payouts
        profit_if_win = (stake * (payout_multiplier - 1.0)) - (stake * slippage_fee_pct)
        loss_if_lose = stake + (stake * slippage_fee_pct)

        p_lose = 1.0 - calibrated_p_win
        ev = (calibrated_p_win * profit_if_win) - (p_lose * loss_if_lose)

        # Breakeven probability
        breakeven_p = loss_if_lose / (profit_if_win + loss_if_lose)
        probability_edge = calibrated_p_win - breakeven_p

        has_positive_edge = (
            (ev > 0.0)
            and (probability_edge >= effective_hurdle)
            and (calibrated_p_win >= self.min_win_probability)
        )

        rejection_reason = None
        if not has_positive_edge:
            if ev <= 0.0:
                rejection_reason = f"NEGATIVE_EV_{ev:+.2f}_USD"
            elif probability_edge < effective_hurdle:
                rejection_reason = f"INSUFFICIENT_PROB_EDGE_{probability_edge:.1%}_LT_{effective_hurdle:.1%}"
            elif calibrated_p_win < self.min_win_probability:
                rejection_reason = f"LOW_WIN_PROB_{calibrated_p_win:.1%}_LT_{self.min_win_probability:.1%}"

        return EVEvaluationResult(
            ev_per_contract=round(ev, 3),
            win_probability=round(calibrated_p_win, 4),
            payout_ratio=round(profit_if_win / loss_if_lose, 3),
            probability_edge=round(probability_edge, 4),
            has_positive_edge=has_positive_edge,
            rejection_reason=rejection_reason,
            sentiment_adjustment=round(sentiment_adj, 4),
            effective_hurdle_rate=round(effective_hurdle, 4),
        )
