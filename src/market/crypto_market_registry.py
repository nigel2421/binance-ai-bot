import logging
from typing import Dict, Any, List, Optional, Tuple
from src.config import config

logger = logging.getLogger("MARKET")

UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "t": 2,
}

# Standard candidate cryptocurrency symbols on Binance
KNOWN_BINANCE_CANDIDATES = [
    ("BTCUSDT", "Bitcoin / USDT"),
    ("ETHUSDT", "Ethereum / USDT"),
    ("SOLUSDT", "Solana / USDT"),
    ("BNBUSDT", "BNB / USDT"),
    ("XRPUSDT", "Ripple / USDT"),
    ("DOGEUSDT", "Dogecoin / USDT"),
    ("ADAUSDT", "Cardano / USDT"),
    ("AVAXUSDT", "Avalanche / USDT"),
    ("LINKUSDT", "Chainlink / USDT"),
    ("NEARUSDT", "NEAR Protocol / USDT"),
]

KNOWN_CRYPTO_CANDIDATES = KNOWN_BINANCE_CANDIDATES

# Legacy candidate cryptocurrency symbols on Deriv (fallback)
KNOWN_DERIV_CANDIDATES = [
    ("cryBTCUSD", "Bitcoin / USD"),
    ("cryETHUSD", "Ethereum / USD"),
    ("crySOLUSD", "Solana / USD"),
    ("cryXRPUSD", "Ripple / USD"),
]


class CryptoSymbolInfo:
    def __init__(self, raw: Dict[str, Any]):
        self.symbol: str = raw.get("symbol") or raw.get("underlying_symbol") or ""
        self.display_name: str = raw.get("display_name") or raw.get("underlying_symbol_name") or self.symbol
        self.market: str = raw.get("market") or "cryptocurrency"
        self.submarket: str = raw.get("submarket", "spot")
        self.market_display_name: str = raw.get("market_display_name", "Cryptocurrency")
        self.submarket_display_name: str = raw.get("submarket_display_name", "Binance USDT Spot")
        self.is_trading_suspended: bool = bool(raw.get("is_trading_suspended", 0))
        self.exchange_is_open: bool = bool(raw.get("exchange_is_open", 1))
        self.status: str = "TRADING" if not self.is_trading_suspended and self.exchange_is_open else "CLOSED"
        
        # Explicit distinction between Market Data Capabilities and Trading Capabilities
        self.market_data_capabilities: Dict[str, Any] = {
            "tick_stream": "AVAILABLE",
            "historical_ticks": "AVAILABLE",
            "candles": "AVAILABLE",
            "available_timeframes": ["1m", "5m", "15m", "30m", "1h", "4h"],
        }
        self.trading_capabilities: Dict[str, Any] = {
            "status": "CONFIRMED",
            "contract_types": ["SPOT", "FUTURES"],
            "min_duration": "1m",
            "max_duration": "24h",
            "barrier_requirements": None,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "display_name": self.display_name,
            "market": self.market,
            "submarket": self.submarket,
            "status": self.status,
            "market_data_capabilities": self.market_data_capabilities,
            "trading_capabilities": self.trading_capabilities,
        }


class CryptoContractCapability:
    def __init__(self, symbol: str, raw_contract: Dict[str, Any]):
        self.symbol: str = symbol
        self.contract_type: str = raw_contract.get("contract_type", "SPOT")
        self.contract_category: str = raw_contract.get("contract_category", "crypto")
        self.contract_display_name: str = raw_contract.get("contract_display_name", f"{symbol} Trading")

        self.min_contract_duration: str = raw_contract.get("min_contract_duration", "1m")
        self.max_contract_duration: str = raw_contract.get("max_contract_duration", "24h")
        self.barrier_category: str = raw_contract.get("barrier_category", "none")
        self.barriers: int = raw_contract.get("barriers", 0)
        self.expiry_type: str = raw_contract.get("expiry_type", "open")
        self.barrier_required: bool = False
        self.raw_data: Dict[str, Any] = raw_contract

        self.min_seconds = self._to_seconds(self.min_contract_duration)
        self.max_seconds = self._to_seconds(self.max_contract_duration)

    @staticmethod
    def _to_seconds(dur_str: str) -> int:
        if not dur_str:
            return 0
        unit = dur_str[-1].lower()
        multiplier = UNIT_SECONDS.get(unit, 60)
        try:
            num = int(dur_str[:-1])
        except ValueError:
            num = 1
        return num * multiplier


class CryptoMarketRegistry:
    """
    Dynamic registry for active Binance Cryptocurrency instruments,
    supporting native exchange discovery, capability tracking, and in-memory caching.
    """

    def __init__(self, client: Optional[Any] = None, binance_client: Optional[Any] = None):
        self.client = client
        if binance_client is not None:
            self.binance_client = binance_client
        elif client is not None and hasattr(client, "get_exchange_info"):
            self.binance_client = client
        elif client is None:
            try:
                from src.api.binance_client import BinanceClient
                self.binance_client = BinanceClient()
            except Exception:
                self.binance_client = None
        else:
            self.binance_client = None

        self.symbols_info: Dict[str, CryptoSymbolInfo] = {}
        self.available_crypto_symbols: List[str] = []
        self.active_crypto_symbols: List[str] = []
        self.quarantined_crypto_symbols: List[str] = []
        self.contract_capabilities: Dict[str, Dict[str, CryptoContractCapability]] = {}

    async def discover_markets(self) -> List[str]:
        """Discover active cryptocurrency instruments from Binance API (fallback to curated pairs)."""
        logger.info("[MARKET] Discovering active cryptocurrency instruments from Binance API...")
        
        self.symbols_info.clear()
        self.available_crypto_symbols.clear()
        self.active_crypto_symbols.clear()
        self.quarantined_crypto_symbols.clear()

        # Check if client with active_symbols request is supplied
        if self.client and hasattr(self.client, "request"):
            try:
                res = await self.client.request({"active_symbols": "brief", "product_type": "basic"})
                raw_symbols = res.get("active_symbols", [])
                if raw_symbols:
                    for s in raw_symbols:
                        sym = s.get("symbol", "")
                        market = s.get("market", "")
                        if market != "cryptocurrency":
                            continue
                        self.available_crypto_symbols.append(sym)
                        sym_info = CryptoSymbolInfo(s)
                        self.symbols_info[sym] = sym_info
                        if s.get("is_trading_suspended") == 0 and s.get("exchange_is_open") == 1:
                            self.active_crypto_symbols.append(sym)
                            self.contract_capabilities[sym] = {
                                "SPOT": CryptoContractCapability(sym, {"contract_type": "SPOT"}),
                            }
                        else:
                            self.quarantined_crypto_symbols.append(sym)
                    return self.active_crypto_symbols
            except Exception as e:
                logger.debug("Failed active_symbols request: %s", e)

        discovered_pairs = []

        # 1. Attempt Binance REST API exchangeInfo query
        if self.binance_client:
            try:
                info = await self.binance_client.get_exchange_info()
                symbols_list = info.get("symbols", [])
                target_quote = config.quote_asset.upper()
                
                # Preferred candidate order
                candidate_symbols = [c[0] for c in KNOWN_BINANCE_CANDIDATES]

                binance_trading_map = {}
                for s in symbols_list:
                    sym = s.get("symbol", "")
                    status = s.get("status", "")
                    quote = s.get("quoteAsset", "")
                    if status == "TRADING" and quote == target_quote:
                        binance_trading_map[sym] = s

                # Prioritize our curated candidate list
                for cand_sym, display in KNOWN_BINANCE_CANDIDATES:
                    if cand_sym in config.quarantined_symbols:
                        self.quarantined_crypto_symbols.append(cand_sym)
                        continue
                    if cand_sym in binance_trading_map:
                        discovered_pairs.append((cand_sym, display))

                # Add additional active symbols if needed up to max_markets_to_watch
                for sym, raw_sym in binance_trading_map.items():
                    if len(discovered_pairs) >= config.max_markets_to_watch:
                        break
                    if sym not in [p[0] for p in discovered_pairs] and sym not in config.quarantined_symbols:
                        base = raw_sym.get("baseAsset", sym.replace(target_quote, ""))
                        discovered_pairs.append((sym, f"{base} / {target_quote}"))

            except Exception as e:
                logger.warning(f"[MARKET] Could not query Binance exchangeInfo: {e}. Falling back to default candidates.")

        # 2. Fallback to candidate list if exchangeInfo query was empty or unavailable
        if not discovered_pairs:
            for sym, display in KNOWN_BINANCE_CANDIDATES:
                if sym in config.quarantined_symbols:
                    self.quarantined_crypto_symbols.append(sym)
                    continue
                discovered_pairs.append((sym, display))

        # Register discovered pairs
        for sym, display in discovered_pairs:
            sym_info = CryptoSymbolInfo({
                "symbol": sym,
                "display_name": display,
                "market": "cryptocurrency",
                "submarket": "spot",
                "exchange_is_open": 1,
                "is_trading_suspended": 0,
            })
            self.symbols_info[sym] = sym_info
            self.available_crypto_symbols.append(sym)
            self.active_crypto_symbols.append(sym)

            # Register standard capabilities
            self.contract_capabilities[sym] = {
                "SPOT": CryptoContractCapability(sym, {"contract_type": "SPOT"}),
                "FUTURES": CryptoContractCapability(sym, {"contract_type": "FUTURES"}),
            }

        logger.info(
            f"[MARKET] BINANCE CRYPTO MARKET DISCOVERY SUMMARY: "
            f"Discovered={len(self.available_crypto_symbols)} | "
            f"Active (TRADING)={len(self.active_crypto_symbols)} | "
            f"Quarantined={len(self.quarantined_crypto_symbols)}"
        )
        return self.active_crypto_symbols

    async def discover_contracts_for_symbol(self, symbol: str) -> Dict[str, CryptoContractCapability]:
        """Confirm trading capabilities for symbol on Binance / Deriv."""
        if self.client and hasattr(self.client, "request"):
            try:
                res = await self.client.request({"contracts_for": symbol})
                available = (res.get("contracts_for") or {}).get("available", [])
                caps = {}
                for c in available:
                    ct = c.get("contract_type")
                    if ct:
                        caps[ct] = CryptoContractCapability(symbol, c)
                self.contract_capabilities[symbol] = caps
                if symbol in self.symbols_info:
                    status = "CONFIRMED" if caps else "UNKNOWN"
                    self.symbols_info[symbol].trading_capabilities.update({
                        "status": status,
                        "contract_types": list(caps.keys()),
                    })
                return caps
            except Exception as e:
                logger.debug("Failed discover_contracts_for_symbol via client: %s", e)

        caps = {
            "SPOT": CryptoContractCapability(symbol, {"contract_type": "SPOT"}),
            "FUTURES": CryptoContractCapability(symbol, {"contract_type": "FUTURES"}),
        }
        self.contract_capabilities[symbol] = caps
        if symbol in self.symbols_info:
            self.symbols_info[symbol].trading_capabilities.update({
                "status": "CONFIRMED",
                "contract_types": ["SPOT", "FUTURES"],
            })
        return caps

    async def discover_all_contracts(self, symbols: Optional[List[str]] = None):
        """Inspect trading capabilities for active symbols."""
        target_symbols = symbols or self.active_crypto_symbols
        for sym in target_symbols:
            await self.discover_contracts_for_symbol(sym)

    def supports(
        self,
        symbol: str,
        contract_type: str,
        duration: int = 1,
        duration_unit: str = "m"
    ) -> Tuple[bool, str]:
        """Check if symbol supports trading contract_type."""
        if symbol not in self.symbols_info:
            return False, f"Symbol {symbol} not recognized in Binance registry"

        sym_info = self.symbols_info[symbol]
        if sym_info.status != "TRADING":
            return False, f"Symbol {symbol} trading is currently {sym_info.status}"

        caps = self.contract_capabilities.get(symbol, {})
        ct_upper = contract_type.upper()
        if caps and ct_upper not in caps:
            return False, f"Contract type {contract_type} not supported for {symbol}"

        return True, "OK"

    def generate_capability_matrix_report(self) -> Dict[str, Any]:
        """Generate structured capability matrix report for all active crypto symbols."""
        report = {}
        for sym, s_info in self.symbols_info.items():
            report[sym] = {
                "symbol": sym,
                "display_name": s_info.display_name,
                "status": s_info.status,
                "market_data_capability": {
                    "historical_data": "YES",
                    "live_ticks": "YES" if s_info.status == "TRADING" else "NO",
                    "candles": "YES",
                },
                "trading_capability": {
                    "status": s_info.trading_capabilities.get("status", "CONFIRMED"),
                    "supported_contracts_count": len(s_info.trading_capabilities.get("contract_types", [])),
                    "contracts": s_info.trading_capabilities.get("contract_types", ["SPOT", "FUTURES"]),
                }
            }
        return report
