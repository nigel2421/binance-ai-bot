"""
Crypto Adaptive Learner: Empirical Win/Loss Tracking & Setup Reputation for Binance.
Borrowed from Deriv AI Bot's proven adaptive learning architecture.
Persists performance per (symbol, strategy, direction) under data/crypto_learning_state.json.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("CRYPTO_ADAPTIVE_LEARNER")

DEFAULT_PATH = Path("data/crypto_learning_state.json")


class CryptoAdaptiveLearner:
    """
    Tracks empirical performance across Binance crypto markets and specialist strategies.
    Adjusts candidate confidence and selection scores based on historical empirical win rate and streaks.
    """

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or DEFAULT_PATH)
        self.stats: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                return data.get("stats") or {}
            except Exception as e:
                logger.warning("Failed loading crypto learning state: %s", e)
        return {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(
                    {
                        "stats": self.stats,
                        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning("Failed saving crypto learning state: %s", e)

    @staticmethod
    def make_key(symbol: str, strategy: str = "Consensus", direction: str = "BULLISH") -> str:
        return f"{symbol.upper()}|{strategy}|{direction.upper()}"

    def record_trade(
        self,
        symbol: str,
        strategy: str,
        direction: str,
        pnl: float,
        is_win: bool,
    ) -> None:
        """Record trade settlement and update win/loss statistics and streak counters."""
        k = self.make_key(symbol, strategy, direction)
        st = self.stats.setdefault(
            k,
            {
                "symbol": symbol,
                "strategy": strategy,
                "direction": direction,
                "wins": 0,
                "losses": 0,
                "streak_loss": 0,
                "streak_win": 0,
                "total_pnl": 0.0,
                "last_ts": time.time(),
            },
        )

        st["last_ts"] = time.time()
        st["total_pnl"] = round(st["total_pnl"] + pnl, 4)

        if is_win:
            st["wins"] += 1
            st["streak_win"] += 1
            st["streak_loss"] = 0
        else:
            st["losses"] += 1
            st["streak_loss"] += 1
            st["streak_win"] = 0

        logger.info(
            "CryptoLearner updated %s: W=%d L=%d streak_loss=%d net_pnl=$%.2f",
            k,
            st["wins"],
            st["losses"],
            st["streak_loss"],
            st["total_pnl"],
        )
        self._save()

    def get_selection_adjustment(self, symbol: str, strategy: str = "Consensus", direction: str = "BULLISH") -> float:
        """
        Calculates an empirical score bonus/penalty (-20.0 to +15.0) based on historical performance.
        """
        k = self.make_key(symbol, strategy, direction)
        st = self.stats.get(k)
        if not st:
            return 0.0

        wins = st.get("wins", 0)
        losses = st.get("losses", 0)
        total = wins + losses
        streak_loss = st.get("streak_loss", 0)

        # Penalize cold streaks heavily
        if streak_loss >= 3:
            return -25.0
        elif streak_loss == 2:
            return -12.0

        if total < 5:
            return 0.0

        wr = wins / total
        pnl = st.get("total_pnl", 0.0)

        if wr >= 0.60 and pnl > 0:
            return min(15.0, (wr - 0.50) * 50.0)
        elif wr < 0.45 or pnl < 0:
            return max(-20.0, (wr - 0.50) * 50.0)

        return 0.0

    def snapshot(self) -> Dict[str, Any]:
        """Summary for API status and dashboard."""
        total_w = sum(s.get("wins", 0) for s in self.stats.values())
        total_l = sum(s.get("losses", 0) for s in self.stats.values())
        total_pnl = sum(s.get("total_pnl", 0.0) for s in self.stats.values())
        return {
            "tracked_setups": len(self.stats),
            "total_wins": total_w,
            "total_losses": total_l,
            "total_pnl": round(total_pnl, 2),
            "top_performers": [
                {"key": k, "pnl": v["total_pnl"], "wr": round(v["wins"] / max(1, v["wins"] + v["losses"]) * 100, 1)}
                for k, v in sorted(self.stats.items(), key=lambda item: item[1]["total_pnl"], reverse=True)[:5]
            ],
        }
