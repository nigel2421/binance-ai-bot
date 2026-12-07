import os
import sys
import logging
from typing import Dict, List, Any
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

logger = logging.getLogger("Config")

def _get_api_token() -> str:
    return (
        os.getenv("DERIV_API_TOKEN") or
        os.getenv("DERIV_TOKEN") or
        ""
    ).strip()

def _get_api_secret() -> str:
    return (
        os.getenv("BINANCE_API_SECRET") or
        os.getenv("Secret Key") or
        os.getenv("SECRET_KEY") or
        ""
    )

class AppConfig(BaseModel):
    # Binance API Configuration (Primary)
    binance_api_key: str = Field(default_factory=lambda: os.getenv("BINANCE_API_KEY", ""))
    binance_api_secret: str = Field(default_factory=_get_api_secret)
    binance_rest_url: str = Field(default_factory=lambda: os.getenv("BINANCE_REST_URL", "https://api.binance.com"))
    binance_ws_url: str = Field(default_factory=lambda: os.getenv("BINANCE_WS_URL", "wss://stream.binance.com:9443"))

    # Optional/Fallback Deriv Fields
    deriv_app_id: str = Field(default_factory=lambda: os.getenv("DERIV_APP_ID", "1089"))
    deriv_api_token: str = Field(default_factory=_get_api_token)
    deriv_ws_url: str = Field(default_factory=lambda: os.getenv("DERIV_WS_URL", "wss://ws.derivws.com/websockets/v3"))
    deriv_api_base: str = Field(default_factory=lambda: os.getenv("DERIV_API_BASE", "https://api.derivws.com"))

    # Global Settings
    quote_asset: str = Field(default_factory=lambda: os.getenv("QUOTE_ASSET", "USDT"))
    default_symbols: List[str] = [
        "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
        "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "NEARUSDT"
    ]
    max_markets_to_watch: int = Field(default_factory=lambda: int(os.getenv("MAX_MARKETS_TO_WATCH", "10")))
    history_lookback_candles: int = Field(default_factory=lambda: int(os.getenv("HISTORY_LOOKBACK_CANDLES", "200")))

    # Safety Locks
    dry_run: bool = Field(default_factory=lambda: os.getenv("DRY_RUN", "true").lower() == "true")
    live_trading: bool = Field(default_factory=lambda: os.getenv("LIVE_TRADING", "false").lower() == "true")
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    # Telegram Notification Credentials
    telegram_bot_token: str = Field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    telegram_chat_id: str = Field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip())

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    # Stage 3 Feature & Indicator Configuration
    ema_fast: int = 9
    ema_medium: int = 21
    ema_slow: int = 50
    sma_fast: int = 20
    sma_slow: int = 200
    rsi_period: int = 14
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    atr_period: int = 14
    adx_period: int = 14
    bb_period: int = 20
    bb_std: float = 2.0
    roc_period: int = 12
    volatility_period: int = 20
    min_candles_required: int = 30

    # Multi-Timeframe Alignment Weights
    timeframe_weights: Dict[str, float] = {
        "1m": 0.10,
        "5m": 0.15,
        "15m": 0.35,
        "30m": 0.15,
        "1h": 0.15,
        "4h": 0.10
    }

    # Quarantined symbols (NO_DATA / invalid historical response on API)
    quarantined_symbols: List[str] = []

    def verify_safety_lock(self):
        """
        Safety lock check.
        - In dry_run / paper mode: verifies LIVE_TRADING=false.
        - In live mode: logs a prominent warning but does NOT crash.
          Use is_live_mode to branch live vs paper execution paths.
        """
        if self.live_trading and not self.dry_run:
            # Live mode explicitly enabled — warn loudly but allow startup
            logger.warning(
                "\n==================================================\n"
                "⚠️  LIVE TRADING MODE ACTIVE\n"
                "DRY_RUN=false | LIVE_TRADING=true\n"
                "Real orders will be submitted to Binance.\n"
                "Ensure API key has Spot/Futures trading permission.\n"
                "==================================================\n"
            )
        elif self.live_trading and self.dry_run:
            logger.warning(
                "[CONFIG] Conflicting flags: LIVE_TRADING=true but DRY_RUN=true. "
                "DRY_RUN takes precedence — no real orders will be placed."
            )
        else:
            # Pure paper / dry-run mode — safe state
            logger.info("[CONFIG] Safety lock verified: DRY_RUN=true, LIVE_TRADING=false (paper mode).")

    @property
    def is_live_mode(self) -> bool:
        """Returns True only when both LIVE_TRADING=true and DRY_RUN=false."""
        return self.live_trading and not self.dry_run

    def get_config_fingerprint(self) -> Dict[str, Any]:
        """Calculates deterministic SHA-256 fingerprint hash of non-sensitive config parameters."""
        import hashlib
        import json

        params = {
            "config_version": "stage6_paper_v1",
            "strategy_version": "v1.0",
            "dry_run": self.dry_run,
            "live_trading": self.live_trading,
            "max_markets_to_watch": self.max_markets_to_watch,
            "ema_fast": self.ema_fast,
            "ema_medium": self.ema_medium,
            "ema_slow": self.ema_slow,
            "sma_fast": self.sma_fast,
            "sma_slow": self.sma_slow,
            "rsi_period": self.rsi_period,
            "timeframe_weights": self.timeframe_weights,
            "quarantined_symbols": sorted(self.quarantined_symbols),
        }
        json_str = json.dumps(params, sort_keys=True)
        config_hash = hashlib.sha256(json_str.encode("utf-8")).hexdigest()[:12]
        return {
            "config_version": "stage6_paper_v1",
            "strategy_version": "v1.0",
            "config_hash": config_hash,
            "parameters": params,
        }

config = AppConfig()
