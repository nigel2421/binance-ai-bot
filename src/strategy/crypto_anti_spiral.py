"""
Crypto Anti-Spiral Engine for Binance.
Borrowed from Deriv AI Bot's proven loss-spiral prevention architecture.
Prevents rapid duplicate entries and revenge trading when a crypto symbol or market regime is bleeding.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, Optional, Tuple

logger = logging.getLogger("CRYPTO_ANTI_SPIRAL")


class CryptoAntiSpiral:
    def __init__(
        self,
        symbol_loss_limit: int = 2,
        symbol_cooldown_sec: int = 30 * 60,       # 30 mins after 2 losses on same coin
        global_loss_limit: int = 3,
        global_cooldown_sec: int = 45 * 60,       # 45 mins regime lock after 3 losses
        min_trade_interval_sec: int = 15 * 60,     # 15 mins between same symbol same side entries
    ):
        self.symbol_loss_limit = symbol_loss_limit
        self.symbol_cooldown_sec = symbol_cooldown_sec
        self.global_loss_limit = global_loss_limit
        self.global_cooldown_sec = global_cooldown_sec
        self.min_trade_interval_sec = min_trade_interval_sec

        self._symbol_streak: Dict[str, int] = {}
        self._symbol_cooldowns: Dict[str, float] = {}
        self._global_streak: int = 0
        self._global_cooldown_until: float = 0.0
        self._last_symbol_side: Dict[str, Tuple[str, float]] = {}

    def record_outcome(self, symbol: str, is_win: bool) -> None:
        now = time.time()
        sym = symbol.upper()

        if is_win:
            self._symbol_streak[sym] = 0
            self._global_streak = 0
            return

        self._symbol_streak[sym] = self._symbol_streak.get(sym, 0) + 1
        self._global_streak += 1

        if self._symbol_streak[sym] >= self.symbol_loss_limit:
            until = now + self.symbol_cooldown_sec
            self._symbol_cooldowns[sym] = until
            logger.warning(
                "🚨 CryptoAntiSpiral: Symbol %s hit %d losses! Enforcing %.0fm cooldown.",
                sym,
                self._symbol_streak[sym],
                self.symbol_cooldown_sec / 60,
            )

        if self._global_streak >= self.global_loss_limit:
            self._global_cooldown_until = now + self.global_cooldown_sec
            logger.warning(
                "🚨 CryptoAntiSpiral: Global loss streak hit %d! Enforcing %.0fm regime lock.",
                self._global_streak,
                self.global_cooldown_sec / 60,
            )

    def allow(self, symbol: str, side: str = "BUY") -> Tuple[bool, str]:
        now = time.time()
        sym = symbol.upper()
        sd = side.upper()

        # Check 1: Global loss streak regime lock
        if now < self._global_cooldown_until:
            rem = (self._global_cooldown_until - now) / 60.0
            return False, f"global_anti_spiral_lock_{rem:.0f}m_remaining"

        # Check 2: Symbol cooldown
        cd = self._symbol_cooldowns.get(sym, 0.0)
        if now < cd:
            rem = (cd - now) / 60.0
            return False, f"{sym}_anti_spiral_cooldown_{rem:.0f}m_remaining"

        # Check 3: Interval between same symbol and same side
        last = self._last_symbol_side.get(sym)
        if last:
            last_side, last_ts = last
            if last_side == sd and (now - last_ts) < self.min_trade_interval_sec:
                rem = (self.min_trade_interval_sec - (now - last_ts)) / 60.0
                return False, f"{sym}_{sd}_interval_block_{rem:.0f}m_remaining"

        return True, "OK"

    def note_execution(self, symbol: str, side: str = "BUY") -> None:
        self._last_symbol_side[symbol.upper()] = (side.upper(), time.time())

    def snapshot(self) -> Dict[str, Any]:
        now = time.time()
        return {
            "global_loss_streak": self._global_streak,
            "global_locked": now < self._global_cooldown_until,
            "global_lock_remaining_min": max(0.0, round((self._global_cooldown_until - now) / 60.0, 1)),
            "active_symbol_cooldowns": {
                k: round((v - now) / 60.0, 1)
                for k, v in self._symbol_cooldowns.items()
                if v > now
            },
        }
