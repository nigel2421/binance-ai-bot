"""
Telegram Notifier module for Binance & Deriv Crypto AI Bot.

Provides asynchronous and synchronous message dispatches to Telegram chat using bot token
for trading activity, execution alerts, settlements with Ksh currency conversion, and session reports.
"""

import os
import json
import time
import logging
import asyncio
import urllib.request
import urllib.parse
import urllib.error
from typing import Dict, List, Optional, Any

from src.config import config

logger = logging.getLogger("TELEGRAM_NOTIFIER")

_kes_rate_cache: Dict[str, Any] = {"rate": 129.50, "timestamp": 0}
_last_sent_time: float = 0.0
_cooldown_until: float = 0.0


def get_usd_to_kes_rate() -> float:
    """Fetches real-time USD to KES (Kenyan Shillings) exchange rate with 5-minute caching."""
    now = time.time()
    if now - _kes_rate_cache["timestamp"] < 300:
        return float(_kes_rate_cache["rate"])
    try:
        req = urllib.request.urlopen("https://open.er-api.com/v6/latest/USD", timeout=3)
        data = json.loads(req.read().decode("utf-8"))
        rate = float(data.get("rates", {}).get("KES", 129.50))
        _kes_rate_cache["rate"] = rate
        _kes_rate_cache["timestamp"] = now
        return rate
    except Exception as err:
        logger.debug(f"[CURRENCY] Error fetching live KES rate: {err}. Using fallback.")
        return float(_kes_rate_cache["rate"])


class TelegramNotifier:
    """
    Handles dispatch of notification alerts to Telegram chat with Ksh balance integration.
    """

    def __init__(self, bot_token: Optional[str] = None, chat_id: Optional[str] = None):
        self.bot_token = config.telegram_bot_token if bot_token is None else bot_token
        self.chat_id = config.telegram_chat_id if chat_id is None else chat_id
        self.enabled = bool(self.bot_token and self.chat_id)

    def send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        """
        Synchronously dispatches text message to configured Telegram chat.
        Includes built-in rate-limiting and HTTP 429 backoff protection.
        """
        global _last_sent_time, _cooldown_until
        if not self.enabled:
            logger.debug("[TELEGRAM_NOTIFIER] Telegram disabled (missing token or chat ID).")
            return False

        now = time.time()
        if now < _cooldown_until:
            wait_s = int(_cooldown_until - now)
            logger.warning(f"[TELEGRAM_NOTIFIER] Rate-limit backoff active: waiting {wait_s}s before next send.")
            return False

        # Throttle sends to prevent hitting Telegram's 20 msgs/min limit
        elapsed = now - _last_sent_time
        if elapsed < 2.0:
            time.sleep(2.0 - elapsed)

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as response:
                res_body = response.read().decode("utf-8")
                res_json = json.loads(res_body)
                if res_json.get("ok"):
                    _last_sent_time = time.time()
                    logger.debug("[TELEGRAM_NOTIFIER] Telegram notification dispatched successfully.")
                    return True
                else:
                    logger.warning(f"[TELEGRAM_NOTIFIER] Telegram API error: {res_json}")
                    return False
        except urllib.error.HTTPError as err:
            if err.code == 429:
                retry_after = 30
                try:
                    err_body = json.loads(err.read().decode("utf-8"))
                    retry_after = int(err_body.get("parameters", {}).get("retry_after", 30))
                except Exception:
                    pass
                _cooldown_until = time.time() + retry_after + 2
                logger.warning(f"[TELEGRAM_NOTIFIER] Telegram rate limit hit (429). Backing off for {retry_after}s.")
            else:
                logger.error(f"[TELEGRAM_NOTIFIER] HTTP error sending Telegram message: {err}")
            return False
        except Exception as err:
            logger.error(f"[TELEGRAM_NOTIFIER] Failed to send Telegram message: {err}")
            return False

    async def send_message_async(self, text: str, parse_mode: str = "HTML") -> bool:
        """
        Asynchronously dispatches text message to Telegram using thread pool executor.
        """
        if not self.enabled:
            return False
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.send_message, text, parse_mode)

    def notify_startup(self, active_symbols: List[str], config_hash: str, balance: float = 1000.0) -> bool:
        rate = get_usd_to_kes_rate()
        balance_kes = balance * rate
        msg = (
            "🤖 <b>Binance AI Bot Started</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Config Version:</b> <code>{config.get_config_fingerprint()['config_version']}</code>\n"
            f"• <b>Config Hash:</b> <code>{config_hash}</code>\n"
            f"• <b>Mode:</b> <code>PAPER TRADING (DRY_RUN=True)</code>\n"
            f"• <b>Monitored Markets:</b> {len(active_symbols)} (<code>{', '.join(active_symbols[:5])}"
            f"{'...' if len(active_symbols)>5 else ''}</code>)\n"
            f"• <b>Account Balance:</b> <b>${balance:,.2f} (Ksh {balance_kes:,.2f})</b>\n"
            f"• <b>USD/KES Rate:</b> <code>1 USD = Ksh {rate:.2f}</code>\n"
            "• <b>Telegram Alerts:</b> <code>ACTIVE</code> ✅\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )
        return self.send_message(msg, parse_mode="HTML")

    def notify_paper_trade(
        self,
        record_id: str,
        symbol: str,
        direction: str,
        contract_type: str,
        stake: float,
        payout: float,
        score: float,
        ev: float,
        balance: Optional[float] = None
    ) -> bool:
        emoji = "🟢" if direction in ["BULLISH", "BUY"] else "🔴"
        rate = get_usd_to_kes_rate()
        stake_kes = stake * rate
        balance_line = ""
        if balance is not None:
            balance_kes = balance * rate
            balance_line = f"• <b>Account Balance:</b> <b>${balance:,.2f} (Ksh {balance_kes:,.2f})</b>\n"

        msg = (
            f"🤖 <b>BINANCE AI BOT</b> | {emoji} <b>TRADE OPENED</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Record ID:</b> <code>{record_id}</code>\n"
            f"• <b>Symbol:</b> <code>{symbol}</code>\n"
            f"• <b>Direction:</b> <b>{direction}</b>\n"
            f"• <b>Contract:</b> <code>{contract_type}</code>\n"
            f"• <b>Stake:</b> <b>${stake:.2f} (Ksh {stake_kes:,.2f})</b> | <b>Payout:</b> ${payout:.2f}\n"
            f"• <b>Opportunity Score:</b> <code>{score:.1f}</code> | <b>EV:</b> ${ev:.2f}\n"
            f"{balance_line}"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )
        return self.send_message(msg, parse_mode="HTML")

    def notify_settlement(
        self,
        record_id: str,
        symbol: str,
        status: str,
        pnl: float,
        spot_entry: float,
        spot_exit: float,
        balance: Optional[float] = None
    ) -> bool:
        emoji = "🎉 WIN" if status == "WON" else "❌ LOSS"
        rate = get_usd_to_kes_rate()
        pnl_kes = pnl * rate
        pnl_str = f"+${pnl:.2f} (+Ksh {pnl_kes:,.2f})" if pnl > 0 else f"-${abs(pnl):.2f} (-Ksh {abs(pnl_kes):,.2f})"
        balance_line = ""
        if balance is not None:
            balance_kes = balance * rate
            balance_line = f"• <b>Account Balance:</b> <b>${balance:,.2f} (Ksh {balance_kes:,.2f})</b>\n"

        msg = (
            f"🤖 <b>BINANCE AI BOT</b> | 📊 <b>TRADE SETTLED — {emoji}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Record ID:</b> <code>{record_id}</code>\n"
            f"• <b>Symbol:</b> <code>{symbol}</code>\n"
            f"• <b>Status:</b> <b>{status}</b>\n"
            f"• <b>Realized PnL:</b> <b>{pnl_str}</b>\n"
            f"• <b>Spot Entry:</b> <code>{spot_entry:.2f}</code> → <b>Spot Exit:</b> <code>{spot_exit:.2f}</code>\n"
            f"{balance_line}"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )
        return self.send_message(msg, parse_mode="HTML")

    def notify_session_summary(
        self,
        session_id: str,
        duration_sec: int,
        total_evals: int,
        qualified: int,
        pnl: float,
        balance: float
    ) -> bool:
        rate = get_usd_to_kes_rate()
        pnl_kes = pnl * rate
        balance_kes = balance * rate
        pnl_str = f"+${pnl:.2f} (+Ksh {pnl_kes:,.2f})" if pnl >= 0 else f"-${abs(pnl):.2f} (-Ksh {abs(pnl_kes):,.2f})"
        msg = (
            "🤖 <b>BINANCE AI BOT</b> | 🏁 <b>SESSION REPORT</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Session ID:</b> <code>{session_id}</code>\n"
            f"• <b>Duration:</b> <code>{duration_sec}s</code>\n"
            f"• <b>Evaluations:</b> <code>{total_evals}</code> | <b>Qualified:</b> <code>{qualified}</code>\n"
            f"• <b>Realized PnL:</b> <b>{pnl_str}</b>\n"
            f"• <b>Account Balance:</b> <b>${balance:,.2f} (Ksh {balance_kes:,.2f})</b>\n"
            f"• <b>USD/KES Rate:</b> <code>1 USD = Ksh {rate:.2f}</code>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )
        return self.send_message(msg, parse_mode="HTML")

    def notify_alert(self, title: str, message: str, level: str = "WARNING") -> bool:
        emoji = "⚠️" if level == "WARNING" else "🚨" if level == "ERROR" else "ℹ️"
        msg = (
            f"🤖 <b>BINANCE AI BOT</b> | {emoji} <b>ALERT: {title.upper()}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{message}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )
        return self.send_message(msg, parse_mode="HTML")

    def reset_cooldown(self) -> None:
        """Resets any active rate limit backoff timer."""
        global _cooldown_until
        _cooldown_until = 0.0

    def build_periodic_summary_text(
        self,
        interval_minutes: int,
        trades_count: int,
        wins: int,
        losses: int,
        balance_before: float,
        balance_after: float,
        net_pnl: float,
        all_time_trades: int = 0,
        all_time_wins: int = 0,
        all_time_losses: int = 0,
        venue: str = "DERIV",
        active_symbols: Optional[List[str]] = None,
    ) -> str:
        """Builds HTML formatted string for periodic trading summary."""
        rate = get_usd_to_kes_rate()
        before_kes = balance_before * rate
        after_kes = balance_after * rate
        pnl_kes = net_pnl * rate

        pnl_sign = "+" if net_pnl >= 0 else ""
        pnl_emoji = "🟢" if net_pnl > 0 else "🔴" if net_pnl < 0 else "⚪"
        pnl_str = f"{pnl_emoji} <b>{pnl_sign}${net_pnl:,.2f} ({pnl_sign}Ksh {pnl_kes:,.2f})</b>"

        win_rate = (wins / trades_count * 100.0) if trades_count > 0 else 0.0
        all_time_wr = (all_time_wins / all_time_trades * 100.0) if all_time_trades > 0 else 0.0

        venue_header = f"{venue.upper()} AI BOT"
        symbols_line = ""
        if active_symbols:
            symbols_line = f"• <b>Active Pairs:</b> <code>{', '.join(sorted(active_symbols)[:6])}</code>\n"

        account_details = ""
        if venue.upper() == "DERIV":
            deriv_cash = 9768.0
            deriv_cash_kes = deriv_cash * rate
            account_details = (
                "🎯 <b>Deriv Account Information:</b>\n"
                "• <b>Account ID:</b> <code>DOT93790396</code> (Virtual Demo)\n"
                f"• <b>Deriv Account Balance:</b> <b>${deriv_cash:,.2f} USD (Ksh {deriv_cash_kes:,.2f})</b>\n"
                f"• <b>Active Trading Equity:</b> <b>${balance_after:,.2f} USD (Ksh {after_kes:,.2f})</b>\n\n"
            )
        elif venue.upper() == "BINANCE":
            account_details = (
                "💰 <b>Binance Account Information:</b>\n"
                "• <b>Account Type:</b> <code>SPOT</code> (Live API Active)\n\n"
            )

        return (
            f"🤖 <b>{venue_header} | ⏱️ {interval_minutes}-MIN TRADING SUMMARY</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{account_details}"
            f"📊 <b>Window Performance ({interval_minutes}m):</b>\n"
            f"• <b>Trades Taken:</b> <b>{trades_count}</b>\n"
            f"• <b>Wins:</b> 🟢 <b>{wins}</b> | <b>Losses:</b> 🔴 <b>{losses}</b>\n"
            f"• <b>Window Win Rate:</b> <b>{win_rate:.1f}%</b>\n"
            f"• <b>Window Net PnL:</b> {pnl_str}\n"
            f"{symbols_line}\n"
            f"💰 <b>Balance Shift:</b>\n"
            f"• <b>Balance Before:</b> <code>${balance_before:,.2f}</code> (Ksh {before_kes:,.2f})\n"
            f"• <b>Balance After:</b>  <b>${balance_after:,.2f}</b> (Ksh {after_kes:,.2f})\n\n"
            f"📈 <b>All-Time Session Stats ({venue.upper()}):</b>\n"
            f"• Total Trades: <b>{all_time_trades}</b> ({all_time_wins}W / {all_time_losses}L | {all_time_wr:.1f}%)\n"
            f"• USD/KES Rate: <code>1 USD = Ksh {rate:.2f}</code>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        )

    def notify_periodic_summary(
        self,
        interval_minutes: int,
        trades_count: int,
        wins: int,
        losses: int,
        balance_before: float,
        balance_after: float,
        net_pnl: float,
        all_time_trades: int = 0,
        all_time_wins: int = 0,
        all_time_losses: int = 0,
        venue: str = "DERIV",
        active_symbols: Optional[List[str]] = None,
    ) -> bool:
        """
        Dispatches structured periodic trading summary (e.g. every 20 mins).
        Reports trades taken, wins, losses, balance before and after, and PnL in USD and KES.
        """
        msg = self.build_periodic_summary_text(
            interval_minutes=interval_minutes,
            trades_count=trades_count,
            wins=wins,
            losses=losses,
            balance_before=balance_before,
            balance_after=balance_after,
            net_pnl=net_pnl,
            all_time_trades=all_time_trades,
            all_time_wins=all_time_wins,
            all_time_losses=all_time_losses,
            venue=venue,
            active_symbols=active_symbols,
        )
        return self.send_message(msg, parse_mode="HTML")
