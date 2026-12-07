"""
Binance Live Order Execution Engine for Crypto AI Bot.

Executes real SPOT and FUTURES market orders against the Binance REST API
with HMAC-SHA256 signed requests, 5-layer safety check protocol, max stake
cap clamping, runtime confirmation locks, open order tracking,
emergency kill switch, and persistent journal integration.

Supports:
  - Binance SPOT:    POST /api/v3/order   (MARKET BUY/SELL)
  - Binance FUTURES: POST /fapi/v1/order  (MARKET LONG/SHORT)
"""

import hashlib
import hmac
import time
import logging
import asyncio
import urllib.parse
import urllib.request
import urllib.error
import json
from dataclasses import dataclass
from typing import Dict, Optional, Any, Literal

from src.config import config
from src.execution.exceptions import LiveTradingSafetyViolation

logger = logging.getLogger("BINANCE_ORDER_EXECUTOR")

# ─────────────────────────────────────────────
# Market type selector
# ─────────────────────────────────────────────
MarketType = Literal["SPOT", "FUTURES"]

BINANCE_SPOT_BASE    = "https://api.binance.com"
BINANCE_FUTURES_BASE = "https://fapi.binance.com"

SPOT_ORDER_PATH           = "/api/v3/order"
FUTURES_ORDER_PATH        = "/fapi/v1/order"
SPOT_ACCOUNT_PATH         = "/api/v3/account"
FUTURES_ACCOUNT_PATH      = "/fapi/v2/account"
SPOT_EXCHANGE_INFO_PATH    = "/api/v3/exchangeInfo"
FUTURES_EXCHANGE_INFO_PATH = "/fapi/v1/exchangeInfo"


# ─────────────────────────────────────────────
# Result dataclasses
# ─────────────────────────────────────────────

@dataclass
class BinanceOrderResult:
    """Result of a single Binance market order attempt."""
    order_id:         Optional[str]   # Binance orderId
    client_order_id:  Optional[str]   # clientOrderId echoed back
    symbol:           str
    side:             str             # "BUY" or "SELL"
    market_type:      str             # "SPOT" or "FUTURES"
    quantity:         float           # Base asset qty executed
    quote_qty:        float           # USD value spent/received
    avg_fill_price:   float           # Weighted average fill price
    commission:       float           # Total fee paid
    commission_asset: str             # Fee asset (BNB, USDT, etc.)
    status:           str             # "FILLED", "REJECTED", "BLOCKED", etc.
    transact_time:    float           # Unix epoch of execution
    balance_after:    Optional[float] # Quote asset balance post-trade
    is_success:       bool
    error_message:    Optional[str] = None


@dataclass
class BinancePosition:
    """Tracks an open Binance live position."""
    order_id:    str
    symbol:      str
    side:        str        # "BUY" or "SELL"
    market_type: str        # "SPOT" or "FUTURES"
    quantity:    float
    avg_entry:   float
    stake_usd:   float
    opened_at:   float
    direction:   str        # "BULLISH" or "BEARISH"
    record_id:   str        # Linked trade journal record_id


# ─────────────────────────────────────────────
# Binance Order Executor
# ─────────────────────────────────────────────

class BinanceOrderExecutor:
    """
    Places real SPOT and FUTURES MARKET orders on Binance with:
    - HMAC-SHA256 signed requests (Binance SIGNED endpoint spec)
    - 5-layer safety check protocol (mirrors DerivOrderExecutor)
    - Automatic lot-size normalisation (stepSize / minQty filtering)
    - Max stake cap clamping before submission
    - Emergency kill switch
    - Open position registry for downstream settlement / tracking
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        market_type: str = "SPOT",
        max_stake_cap_usd: float = 50.0,
        allow_live_execution: bool = False,
        recv_window: int = 5000,
    ):
        self.api_key              = api_key    or config.binance_api_key
        self.api_secret           = api_secret or config.binance_api_secret
        self.market_type          = market_type
        self.max_stake_cap        = max_stake_cap_usd
        self.allow_live_execution = allow_live_execution
        self.recv_window          = max(recv_window, 10000)
        self._time_offset: int    = 0

        self.kill_switch_active = False
        self.kill_switch_reason = ""

        # Open live position registry: {symbol -> BinancePosition}
        self.open_positions: Dict[str, BinancePosition] = {}

        # LOT_SIZE filter cache: {symbol -> {"step_size": float, "min_qty": float}}
        self._lot_filter_cache: Dict[str, Dict[str, float]] = {}

        self._base_url   = BINANCE_FUTURES_BASE if market_type == "FUTURES" else BINANCE_SPOT_BASE
        self._order_path = FUTURES_ORDER_PATH   if market_type == "FUTURES" else SPOT_ORDER_PATH

        # Synchronize timestamp offset with Binance server
        self._sync_time()

        logger.info(
            f"[BINANCE_EXECUTOR] Initialised — market={market_type}, "
            f"max_stake=${max_stake_cap_usd:.2f}, allow_live={allow_live_execution}, "
            f"time_offset={self._time_offset}ms"
        )

    # ── Time Drift Synchronization ─────────────────────────────────────────────

    def _sync_time(self) -> None:
        """Synchronizes time offset with Binance REST API to prevent -1021 recvWindow errors."""
        try:
            time_path = "/fapi/v1/time" if self.market_type == "FUTURES" else "/api/v3/time"
            req = urllib.request.Request(f"{self._base_url}{time_path}", headers={"User-Agent": "DerivCryptoAIBot/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                server_time = int(data.get("serverTime", 0))
                if server_time > 0:
                    self._time_offset = server_time - int(time.time() * 1000)
                    logger.debug(f"[BINANCE_EXECUTOR] Synced Binance server time offset: {self._time_offset}ms")
        except Exception as exc:
            logger.warning(f"[BINANCE_EXECUTOR] Could not sync Binance server time: {exc}")

    def _timestamp(self) -> int:
        return int(time.time() * 1000 + self._time_offset)

    # ── Kill Switch ────────────────────────────────────────────────────────────

    def trigger_kill_switch(self, reason: str) -> None:
        """Activates emergency kill switch, blocking all future live executions."""
        self.kill_switch_active = True
        self.kill_switch_reason = reason
        logger.critical(f"[BINANCE_EXECUTOR] EMERGENCY KILL SWITCH ACTIVATED: {reason}")

    def reset_kill_switch(self) -> None:
        """Resets emergency kill switch to operational."""
        self.kill_switch_active = False
        self.kill_switch_reason = ""
        logger.info("[BINANCE_EXECUTOR] Emergency kill switch reset to operational.")

    # ── HMAC Signing ──────────────────────────────────────────────────────────

    def _sign(self, params: Dict[str, Any]) -> str:
        """Returns HMAC-SHA256 hex signature for the given parameter dict."""
        query_string = urllib.parse.urlencode(params)
        return hmac.new(
            self.api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _headers(self) -> Dict[str, str]:
        return {
            "X-MBX-APIKEY": self.api_key,
            "Content-Type": "application/x-www-form-urlencoded",
        }

    # ── Low-level HTTP helpers ─────────────────────────────────────────────────

    def _http_post(self, path: str, params: Dict[str, Any], retry_on_drift: bool = True) -> Dict[str, Any]:
        """
        Sends authenticated POST to Binance REST API.
        Binance always returns a JSON body even on error — parse and return it.
        """
        params["timestamp"]  = self._timestamp()
        params["recvWindow"] = self.recv_window
        params["signature"]  = self._sign(params)

        encoded = urllib.parse.urlencode(params).encode("utf-8")
        url     = f"{self._base_url}{path}"

        req = urllib.request.Request(
            url, data=encoded, headers=self._headers(), method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8")
            try:
                res = json.loads(body)
                if res.get("code") == -1021 and retry_on_drift:
                    self._sync_time()
                    params_copy = dict(params)
                    params_copy.pop("signature", None)
                    return self._http_post(path, params_copy, retry_on_drift=False)
                return res
            except Exception:
                raise err

    def _http_get(self, path: str, params: Optional[Dict[str, Any]] = None, retry_on_drift: bool = True) -> Dict[str, Any]:
        """Sends authenticated GET to Binance REST API."""
        p = dict(params or {})
        p["timestamp"]  = self._timestamp()
        p["recvWindow"] = self.recv_window
        p["signature"]  = self._sign(p)

        url = f"{self._base_url}{path}?{urllib.parse.urlencode(p)}"
        req = urllib.request.Request(url, headers=self._headers(), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8")
            try:
                res = json.loads(body)
                if res.get("code") == -1021 and retry_on_drift:
                    self._sync_time()
                    p_copy = dict(params or {})
                    return self._http_get(path, p_copy, retry_on_drift=False)
                return res
            except Exception:
                raise err

    # ── Lot-size filtering ─────────────────────────────────────────────────────

    def _fetch_lot_filter(self, symbol: str) -> Dict[str, float]:
        """
        Fetches and caches the LOT_SIZE filter (stepSize, minQty) for a symbol.
        Falls back to 5 decimal places on any failure.
        """
        if symbol in self._lot_filter_cache:
            return self._lot_filter_cache[symbol]

        info_path = (
            FUTURES_EXCHANGE_INFO_PATH if self.market_type == "FUTURES"
            else SPOT_EXCHANGE_INFO_PATH
        )
        try:
            url = f"{self._base_url}{info_path}"
            with urllib.request.urlopen(url, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            for sym_info in data.get("symbols", []):
                if sym_info.get("symbol") == symbol:
                    for f in sym_info.get("filters", []):
                        if f.get("filterType") == "LOT_SIZE":
                            result = {
                                "step_size": float(f.get("stepSize", 0.00001)),
                                "min_qty":   float(f.get("minQty",   0.00001)),
                            }
                            self._lot_filter_cache[symbol] = result
                            return result
        except Exception as err:
            logger.warning(
                f"[BINANCE_EXECUTOR] Failed to fetch LOT_SIZE for {symbol}: {err}"
            )

        default = {"step_size": 0.00001, "min_qty": 0.00001}
        self._lot_filter_cache[symbol] = default
        return default

    def _normalize_quantity(self, symbol: str, raw_qty: float) -> float:
        """
        Floors quantity to Binance stepSize precision.
        Returns 0.0 if result is below minQty.
        """
        lot  = self._fetch_lot_filter(symbol)
        step = lot["step_size"] if lot["step_size"] > 0 else 0.00001

        normalized = (raw_qty // step) * step

        # Keep correct decimal precision
        decimals   = max(0, len(str(step).rstrip("0").split(".")[-1]))
        normalized = round(normalized, decimals)

        if normalized < lot["min_qty"]:
            logger.warning(
                f"[BINANCE_EXECUTOR] Normalized qty {normalized} < minQty "
                f"{lot['min_qty']} for {symbol} — would be rejected by Binance."
            )
            return 0.0

        return normalized

    # ── Account balance helper ─────────────────────────────────────────────────

    def fetch_quote_balance(self, quote_asset: str = "USDT") -> Optional[float]:
        """Fetches the free quote asset balance from Binance. Returns None on failure."""
        try:
            if self.market_type == "FUTURES":
                resp = self._http_get(FUTURES_ACCOUNT_PATH)
                for asset in resp.get("assets", []):
                    if asset.get("asset") == quote_asset:
                        return float(asset.get("availableBalance", 0.0))
            else:
                resp = self._http_get(SPOT_ACCOUNT_PATH)
                for bal in resp.get("balances", []):
                    if bal.get("asset") == quote_asset:
                        return float(bal.get("free", 0.0))
        except Exception as err:
            logger.error(
                f"[BINANCE_EXECUTOR] Failed to fetch {quote_asset} balance: {err}"
            )
        return None

    # ── 5-Layer Safety Check ───────────────────────────────────────────────────

    def _safety_check(self, symbol: str, side: str, stake_usd: float) -> Optional[str]:
        """
        Runs all 5 safety checks sequentially.
        Returns an error message string if any check fails, or None if all pass.
        """
        # Check 1: Configuration safety flags (.env)
        if config.dry_run or not config.live_trading:
            return (
                f"[SAFETY_VIOLATION] Live order blocked: "
                f"DRY_RUN={config.dry_run}, LIVE_TRADING={config.live_trading}. "
                "Set DRY_RUN=false and LIVE_TRADING=true in .env to enable real trading."
            )

        # Check 2: Runtime confirmation lock
        if not self.allow_live_execution:
            return (
                "[SAFETY_VIOLATION] Live execution blocked: "
                "BinanceOrderExecutor.allow_live_execution is False. "
                "Explicitly set allow_live_execution=True when constructing the executor."
            )

        # Check 3: Emergency kill switch
        if self.kill_switch_active:
            return f"[KILL_SWITCH_ACTIVE] Live execution blocked: {self.kill_switch_reason}"

        # Check 4: Max stake cap
        if stake_usd > self.max_stake_cap:
            return (
                f"[STAKE_CAP_EXCEEDED] Requested stake ${stake_usd:.2f} exceeds "
                f"max_stake_cap ${self.max_stake_cap:.2f}."
            )

        # Check 5: API credentials present
        if not self.api_key or not self.api_secret:
            return (
                "[CREDENTIALS_MISSING] BINANCE_API_KEY or BINANCE_API_SECRET is empty. "
                "Check your .env file."
            )

        return None  # All 5 checks passed

    # ── Core: execute_market_order ─────────────────────────────────────────────

    async def execute_market_order(
        self,
        symbol: str,
        side: str,
        stake_usd: float,
        current_price: float,
        direction: str = "BULLISH",
        record_id: str = "",
        quote_asset: str = "USDT",
    ) -> BinanceOrderResult:
        """
        Submits a MARKET order to Binance (SPOT or FUTURES) after all 5 safety checks.
        Quantity is derived from stake_usd / current_price, then normalised to
        Binance LOT_SIZE stepSize rules.

        Args:
            symbol:        Binance trading pair, e.g. "BTCUSDT"
            side:          "BUY" or "SELL"
            stake_usd:     USD value to trade (capped at max_stake_cap)
            current_price: Live price used to compute base quantity
            direction:     "BULLISH" or "BEARISH" — stored in position record
            record_id:     Trade journal record_id to link this execution to
            quote_asset:   Quote asset for post-trade balance check ("USDT")
        """
        _ts = time.time()

        # ── Safety gate ───────────────────────────────────────────────────────
        err_msg = self._safety_check(symbol, side, stake_usd)
        if err_msg:
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=None,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=0.0, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="BLOCKED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        # ── Clamp stake to cap ────────────────────────────────────────────────
        effective_stake = min(stake_usd, self.max_stake_cap)

        # ── Quantity calculation and normalisation ────────────────────────────
        if current_price <= 0:
            err_msg = f"[INVALID_PRICE] current_price={current_price} invalid for {symbol}."
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=None,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=0.0, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="REJECTED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        raw_qty = effective_stake / current_price
        loop    = asyncio.get_event_loop()
        qty     = await loop.run_in_executor(None, self._normalize_quantity, symbol, raw_qty)

        if qty <= 0.0:
            err_msg = (
                f"[QUANTITY_TOO_SMALL] Normalized qty=0 for {symbol} "
                f"(stake=${effective_stake:.2f}, price={current_price}). "
                "Increase stake or choose a lower-priced symbol."
            )
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=None,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=0.0, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="REJECTED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        # ── Build signed order payload ─────────────────────────────────────────
        # clientOrderId max 36 chars per Binance spec
        client_order_id = f"bot_{record_id}_{int(_ts)}"[:36]

        params: Dict[str, Any] = {
            "symbol":           symbol,
            "side":             side.upper(),
            "type":             "MARKET",
            "quantity":         qty,
            "newClientOrderId": client_order_id,
        }

        # Futures: set positionSide for one-way mode (BOTH) or hedge mode
        if self.market_type == "FUTURES":
            params["positionSide"] = "LONG" if side.upper() == "BUY" else "SHORT"

        # ── Submit to Binance ─────────────────────────────────────────────────
        try:
            logger.info(
                f"[BINANCE_EXECUTOR] Submitting {self.market_type} MARKET {side} "
                f"{qty} {symbol} (~${effective_stake:.2f}) | record={record_id}"
            )
            response = await loop.run_in_executor(
                None, self._http_post, self._order_path, params
            )
        except Exception as exc:
            err_msg = f"[NETWORK_ERROR] HTTP exception submitting order: {exc}"
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=client_order_id,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=qty, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="ERROR", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        # ── Parse Binance response ─────────────────────────────────────────────
        # Binance error responses have a negative "code" field
        if "code" in response and int(response.get("code", 0)) < 0:
            err_msg = (
                f"[BINANCE_API_ERROR] code={response.get('code')} "
                f"msg={response.get('msg', 'Unknown error')}"
            )
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=client_order_id,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=qty, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="REJECTED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        # ── Extract fill details ───────────────────────────────────────────────
        order_id    = str(response.get("orderId", ""))
        status      = str(response.get("status", "UNKNOWN"))
        transact_ms = float(response.get("transactTime", _ts * 1000))

        fills       = response.get("fills", [])
        total_qty   = 0.0
        total_val   = 0.0
        total_comm  = 0.0
        comm_asset  = ""

        for fill in fills:
            fqty        = float(fill.get("qty",       0.0))
            fprice      = float(fill.get("price",     0.0))
            fcomm       = float(fill.get("commission", 0.0))
            total_qty  += fqty
            total_val  += fqty * fprice
            total_comm += fcomm
            comm_asset  = fill.get("commissionAsset", comm_asset)

        avg_fill  = (total_val / total_qty) if total_qty > 0 else current_price
        quote_qty = float(response.get("cummulativeQuoteQty", total_val))

        # Post-trade balance (best-effort, non-blocking)
        balance_after: Optional[float] = None
        try:
            balance_after = await loop.run_in_executor(
                None, self.fetch_quote_balance, quote_asset
            )
        except Exception:
            pass

        logger.info(
            f"[BINANCE_EXECUTOR] \u2705 LIVE ORDER FILLED | "
            f"orderId={order_id} | {side} {total_qty:.6f} {symbol} "
            f"@ avg ${avg_fill:.4f} | quote=${quote_qty:.2f} | "
            f"fee={total_comm:.6f} {comm_asset} | "
            f"balance_after=${balance_after}"
        )

        result = BinanceOrderResult(
            order_id          = order_id,
            client_order_id   = str(response.get("clientOrderId", client_order_id)),
            symbol            = symbol,
            side              = side,
            market_type       = self.market_type,
            quantity          = total_qty,
            quote_qty         = quote_qty,
            avg_fill_price    = avg_fill,
            commission        = total_comm,
            commission_asset  = comm_asset,
            status            = status,
            transact_time     = transact_ms / 1000.0,
            balance_after     = balance_after,
            is_success        = (status == "FILLED"),
            error_message     = None,
        )

        # ── Register open position ─────────────────────────────────────────────
        if result.is_success and record_id:
            self.open_positions[symbol] = BinancePosition(
                order_id    = order_id,
                symbol      = symbol,
                side        = side,
                market_type = self.market_type,
                quantity    = total_qty,
                avg_entry   = avg_fill,
                stake_usd   = quote_qty,
                opened_at   = transact_ms / 1000.0,
                direction   = direction,
                record_id   = record_id,
            )
            logger.debug(
                f"[BINANCE_EXECUTOR] Position registered: "
                f"{symbol} {direction} qty={total_qty:.6f} entry={avg_fill:.4f}"
            )

        return result

    # ── Convenience wrappers ───────────────────────────────────────────────────

    async def open_long(
        self,
        symbol: str,
        stake_usd: float,
        current_price: float,
        record_id: str = "",
        quote_asset: str = "USDT",
    ) -> BinanceOrderResult:
        """Opens a LONG (BUY) market order. Works for both SPOT and FUTURES."""
        return await self.execute_market_order(
            symbol=symbol, side="BUY", stake_usd=stake_usd,
            current_price=current_price, direction="BULLISH",
            record_id=record_id, quote_asset=quote_asset,
        )

    async def close_long(
        self,
        symbol: str,
        quantity: float,
        record_id: str = "",
        quote_asset: str = "USDT",
    ) -> BinanceOrderResult:
        """
        Closes an open LONG by selling the exact quantity.
        FUTURES: sends as reduceOnly LONG-side SELL.
        """
        _ts  = time.time()
        loop = asyncio.get_event_loop()

        err_msg = self._safety_check(symbol, "SELL", 0.0)
        if err_msg:
            logger.error(f"[BINANCE_EXECUTOR] {err_msg}")
            return BinanceOrderResult(
                order_id=None, client_order_id=None,
                symbol=symbol, side="SELL", market_type=self.market_type,
                quantity=0.0, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="BLOCKED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err_msg,
            )

        norm_qty = await loop.run_in_executor(None, self._normalize_quantity, symbol, quantity)
        client_order_id = f"bot_{record_id}_cls_{int(_ts)}"[:36]

        params: Dict[str, Any] = {
            "symbol":           symbol,
            "side":             "SELL",
            "type":             "MARKET",
            "quantity":         norm_qty,
            "newClientOrderId": client_order_id,
        }
        if self.market_type == "FUTURES":
            params["positionSide"] = "LONG"
            params["reduceOnly"]   = "true"

        try:
            response = await loop.run_in_executor(
                None, self._http_post, self._order_path, params
            )
        except Exception as exc:
            err = f"[NETWORK_ERROR] close_long exception: {exc}"
            logger.error(f"[BINANCE_EXECUTOR] {err}")
            return BinanceOrderResult(
                order_id=None, client_order_id=client_order_id,
                symbol=symbol, side="SELL", market_type=self.market_type,
                quantity=norm_qty, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="ERROR", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err,
            )

        return self._parse_order_response(
            response, symbol, "SELL", norm_qty, quote_asset, _ts, client_order_id
        )

    async def open_short(
        self,
        symbol: str,
        stake_usd: float,
        current_price: float,
        record_id: str = "",
        quote_asset: str = "USDT",
    ) -> BinanceOrderResult:
        """Opens a SHORT (SELL) position. FUTURES only."""
        if self.market_type != "FUTURES":
            err = "[UNSUPPORTED] Short positions require market_type='FUTURES'."
            logger.error(f"[BINANCE_EXECUTOR] {err}")
            return BinanceOrderResult(
                order_id=None, client_order_id=None,
                symbol=symbol, side="SELL", market_type=self.market_type,
                quantity=0.0, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="REJECTED", transact_time=time.time(),
                balance_after=None, is_success=False, error_message=err,
            )
        return await self.execute_market_order(
            symbol=symbol, side="SELL", stake_usd=stake_usd,
            current_price=current_price, direction="BEARISH",
            record_id=record_id, quote_asset=quote_asset,
        )

    # ── Internal: shared response parser ──────────────────────────────────────

    def _parse_order_response(
        self,
        response: Dict[str, Any],
        symbol: str,
        side: str,
        qty: float,
        quote_asset: str,
        _ts: float,
        client_order_id: str,
    ) -> BinanceOrderResult:
        if "code" in response and int(response.get("code", 0)) < 0:
            err = (
                f"[BINANCE_API_ERROR] code={response.get('code')} "
                f"msg={response.get('msg')}"
            )
            logger.error(f"[BINANCE_EXECUTOR] {err}")
            return BinanceOrderResult(
                order_id=None, client_order_id=client_order_id,
                symbol=symbol, side=side, market_type=self.market_type,
                quantity=qty, quote_qty=0.0, avg_fill_price=0.0,
                commission=0.0, commission_asset="",
                status="REJECTED", transact_time=_ts,
                balance_after=None, is_success=False, error_message=err,
            )

        order_id    = str(response.get("orderId", ""))
        status      = str(response.get("status", "UNKNOWN"))
        transact_ms = float(response.get("transactTime", _ts * 1000))
        fills       = response.get("fills", [])

        total_qty   = sum(float(f.get("qty",       0)) for f in fills)
        total_val   = sum(float(f.get("qty",       0)) * float(f.get("price", 0)) for f in fills)
        total_comm  = sum(float(f.get("commission", 0)) for f in fills)
        comm_asset  = fills[-1].get("commissionAsset", "") if fills else ""
        avg_fill    = (total_val / total_qty) if total_qty > 0 else 0.0
        quote_qty_v = float(response.get("cummulativeQuoteQty", total_val))

        # Remove position from registry (trade closed)
        if symbol in self.open_positions:
            del self.open_positions[symbol]
            logger.debug(f"[BINANCE_EXECUTOR] Position closed and removed for {symbol}.")

        return BinanceOrderResult(
            order_id          = order_id,
            client_order_id   = str(response.get("clientOrderId", client_order_id)),
            symbol            = symbol,
            side              = side,
            market_type       = self.market_type,
            quantity          = total_qty,
            quote_qty         = quote_qty_v,
            avg_fill_price    = avg_fill,
            commission        = total_comm,
            commission_asset  = comm_asset,
            status            = status,
            transact_time     = transact_ms / 1000.0,
            balance_after     = None,
            is_success        = (status == "FILLED"),
        )

    # ── Status helpers ─────────────────────────────────────────────────────────

    def get_open_positions(self) -> Dict[str, BinancePosition]:
        """Returns a snapshot of the current open live positions registry."""
        return dict(self.open_positions)

    def close_position_record(self, symbol: str) -> None:
        """
        Removes a symbol from the open positions registry after settlement.
        Call this after a successful close_long / close_short confirmation.
        """
        if symbol in self.open_positions:
            del self.open_positions[symbol]
            logger.debug(f"[BINANCE_EXECUTOR] Position record removed for {symbol}.")

    def is_operational(self) -> bool:
        """Returns True if the executor is fully ready for live trades."""
        return (
            not self.kill_switch_active
            and self.allow_live_execution
            and bool(self.api_key)
            and bool(self.api_secret)
            and not config.dry_run
            and config.live_trading
        )

    def status_summary(self) -> Dict[str, Any]:
        """Returns a diagnostic status dict for dashboard and health monitoring."""
        return {
            "market_type":           self.market_type,
            "is_operational":        self.is_operational(),
            "kill_switch_active":    self.kill_switch_active,
            "kill_switch_reason":    self.kill_switch_reason,
            "allow_live_execution":  self.allow_live_execution,
            "dry_run":               config.dry_run,
            "live_trading":          config.live_trading,
            "max_stake_cap_usd":     self.max_stake_cap,
            "open_positions_count":  len(self.open_positions),
            "open_symbols":          list(self.open_positions.keys()),
        }
