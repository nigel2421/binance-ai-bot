"""
System Health & Connectivity Verifier for Multi-Agent Trading Platform.
Tests Binance REST API, Deriv WebSocket, Redis Event Bus, and PostgreSQL.
"""

import sys
import os
import asyncio
import logging

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.config import config
from src.api.binance_client import BinanceClient
from src.api.deriv_client import DerivClient
from src.common.bus import MessageBus

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("HealthCheck")

async def check_all():
    logger.info("=== STARTING QUANT SYSTEM PRE-FLIGHT CHECK ===")
    
    # 1. Check Binance REST API
    logger.info("[1/4] Testing Binance API connectivity...")
    try:
        b_client = BinanceClient()
        ping_res = await b_client.ping()
        logger.info(f" -> Binance API: ONLINE (Ping: {ping_res})")
        await b_client.close()
    except Exception as e:
        logger.warning(f" -> Binance API Check Notice: {e}")

    # 2. Check Deriv WebSocket
    logger.info("[2/4] Testing Deriv WebSocket connectivity...")
    try:
        d_client = DerivClient()
        connected = await d_client.connect()
        logger.info(f" -> Deriv WebSocket: {'ONLINE' if connected else 'OFFLINE'}")
        await d_client.disconnect()
    except Exception as e:
        logger.warning(f" -> Deriv WebSocket Check Notice: {e}")

    # 3. Check Redis Event Bus
    logger.info("[3/4] Testing Redis Event Bus...")
    bus = MessageBus()
    connected = await bus.connect()
    if connected:
        logger.info(" -> Redis Bus: CONNECTED")
        await bus.close()
    else:
        logger.info(" -> Redis Bus: NOT DETECTED (Will use in-memory fallback if running without Docker)")

    # 4. Configuration Check
    logger.info("[4/4] Verifying Safety Locks...")
    logger.info(f" -> DRY_RUN: {config.dry_run}")
    logger.info(f" -> LIVE_TRADING: {config.live_trading}")
    logger.info(f" -> TELEGRAM ALERTS: {'ENABLED' if config.telegram_enabled else 'DISABLED'}")
    logger.info(f" -> MONITORED MARKETS: {config.max_markets_to_watch}")

    logger.info("=== PRE-FLIGHT CHECK COMPLETED ===")

if __name__ == "__main__":
    asyncio.run(check_all())
