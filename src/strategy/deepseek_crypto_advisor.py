"""
DeepSeek Crypto Advisor for Binance AI Bot.
Borrowed from Deriv AI Bot's proven LLM strategy analysis architecture.
Analyzes crypto trade history, detects loss archetypes, and provides automated setup adjustments.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("DEEPSEEK_CRYPTO_ADVISOR")

DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"
REPORT_PATH = Path("data/deepseek_crypto_report.json")
STATE_PATH = Path("data/deepseek_crypto_state.json")

_SYSTEM_PROMPT = """\
You are an expert quantitative crypto portfolio analyst for a Binance automated trading bot.
You receive structured JSON trade performance data for spot crypto pairs.
Your job is to:
  1. Identify which cryptocurrency symbols and strategies are profitable vs losing.
  2. Detect market regime patterns in losses (e.g. Breakout failing in Ranging, Trend failing in Choppy).
  3. Recommend specific actionable bans or boosts for specific symbols and strategy specialists.
  4. Recommend minimum opportunity score threshold adjustments.
  5. Rate overall crypto portfolio health: HEALTHY / WATCH / STRUGGLING / BAN.

Respond with a JSON object (no markdown):
{
  "portfolio_health": "HEALTHY|WATCH|STRUGGLING|BAN",
  "win_rate": 0.0,
  "summary": "2-3 sentence summary",
  "ban_symbols": ["SYMBOL", ...],
  "boost_symbols": ["SYMBOL", ...],
  "ban_strategies": ["StrategyName", ...],
  "score_threshold_recommendation": 65.0,
  "actionable_hints": ["hint1", "hint2"]
}
"""


class DeepSeekCryptoAdvisor:
    def __init__(
        self,
        db_path: str = "config/trade_journal.db",
        report_path: Optional[Path] = None,
        state_path: Optional[Path] = None,
    ):
        self.db_path = db_path
        self.report_path = Path(report_path or REPORT_PATH)
        self.state_path = Path(state_path or STATE_PATH)

        self.api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
        # Also check Deriv .env if not set in environment
        if not self.api_key:
            try:
                deriv_env = Path("c:/Users/user/Documents/trading/deriv-ai-bot/.env")
                if deriv_env.is_file():
                    for line in deriv_env.read_text(encoding="utf-8").splitlines():
                        if line.startswith("DEEPSEEK_API_KEY="):
                            self.api_key = line.split("=", 1)[1].strip()
                            break
            except Exception:
                pass

        self.enabled: bool = os.getenv("DEEPSEEK_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
        self.model: str = os.getenv("DEEPSEEK_MODEL", DEFAULT_MODEL)
        self.base_url: str = os.getenv("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        self.analyze_every: int = max(10, int(os.getenv("DEEPSEEK_CRYPTO_ANALYZE_EVERY", "30")))

        self._trade_counter: int = 0
        self._last_report: Dict[str, Any] = self._load_report()

    def _load_report(self) -> Dict[str, Any]:
        if self.report_path.is_file():
            try:
                return json.loads(self.report_path.read_text(encoding="utf-8"))
            except Exception as e:
                logger.debug("Failed loading crypto deepseek report: %s", e)
        return {}

    def _save_report(self, report: Dict[str, Any]) -> None:
        try:
            self.report_path.parent.mkdir(parents=True, exist_ok=True)
            self.report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        except Exception as e:
            logger.debug("Failed saving crypto deepseek report: %s", e)

    def record_close(self) -> Optional[Dict[str, Any]]:
        self._trade_counter += 1
        if self._trade_counter >= self.analyze_every:
            self._trade_counter = 0
            return self.run_analysis()
        return None

    def run_analysis(self) -> Optional[Dict[str, Any]]:
        if not self.enabled or not self.api_key:
            logger.info("DeepSeek Crypto Advisor skipped (disabled or no API key)")
            return None

        trades = self._load_recent_trades(limit=100)
        if len(trades) < 5:
            logger.info("DeepSeek Crypto: insufficient trades for audit (%d < 5)", len(trades))
            return None

        payload = self._summarize_trades(trades)
        recommendation = self._call_deepseek(payload)
        if not recommendation:
            return None

        report = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "trades_analyzed": len(trades),
            "payload_summary": payload,
            "recommendation": recommendation,
        }
        self._last_report = report
        self._save_report(report)
        logger.info(
            "DeepSeek Crypto analysis complete | health=%s | wr=%.1f%%",
            recommendation.get("portfolio_health"),
            payload.get("win_rate", 0.0),
        )
        return report

    def _load_recent_trades(self, limit: int = 100) -> List[Dict[str, Any]]:
        if not os.path.exists(self.db_path):
            return []
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT symbol, direction, contract_type, stake, payout, spot_entry,
                           spot_exit, opportunity_score, status, pnl, settled_at
                    FROM journal_records
                    WHERE status IN ('WON', 'LOST', 'SETTLED', 'CLOSED')
                    ORDER BY timestamp DESC LIMIT ?
                    """,
                    (limit,),
                )
                rows = cursor.fetchall()
                return [
                    {
                        "symbol": r[0],
                        "direction": r[1],
                        "contract_type": r[2],
                        "stake": r[3],
                        "payout": r[4],
                        "spot_entry": r[5],
                        "spot_exit": r[6],
                        "score": r[7],
                        "status": r[8],
                        "pnl": r[9],
                        "settled_at": r[10],
                    }
                    for r in rows
                ]
        except Exception as e:
            logger.warning("DeepSeek Crypto: failed to load database trades: %s", e)
            return []

    def _summarize_trades(self, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
        wins = sum(1 for t in trades if (t.get("pnl") or 0) > 0 or t.get("status") == "WON")
        losses = sum(1 for t in trades if (t.get("pnl") or 0) < 0 or t.get("status") == "LOST")
        total_pnl = sum(float(t.get("pnl") or 0.0) for t in trades)
        by_symbol = {}
        for t in trades:
            s = t.get("symbol", "UNKNOWN")
            entry = by_symbol.setdefault(s, {"trades": 0, "wins": 0, "losses": 0, "pnl": 0.0})
            entry["trades"] += 1
            pnl = float(t.get("pnl") or 0.0)
            entry["pnl"] = round(entry["pnl"] + pnl, 2)
            if pnl > 0 or t.get("status") == "WON":
                entry["wins"] += 1
            else:
                entry["losses"] += 1

        total = wins + losses
        wr = round((wins / total * 100.0), 1) if total > 0 else 0.0
        return {
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate": wr,
            "total_pnl": round(total_pnl, 2),
            "by_symbol": by_symbol,
        }

    def _call_deepseek(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        endpoint = f"{self.base_url}/chat/completions"
        user_prompt = (
            "Analyze this Binance crypto bot performance data and return a JSON strategy review:\n"
            + json.dumps(payload, indent=2)
        )
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.2,
                "max_tokens": 800,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "BinanceAIBot/2.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception as e:
            logger.warning("DeepSeek Crypto API call error: %s", e)
            return None

    def snapshot(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled and bool(self.api_key),
            "latest_report": self._last_report,
            "trades_until_next": max(0, self.analyze_every - self._trade_counter),
        }
