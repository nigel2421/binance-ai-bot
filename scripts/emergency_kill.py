"""
CLI Emergency Kill Switch.
Broadcasts emergency close commands across all trading agents immediately.
"""

import sys
import os
import asyncio
import logging
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.common.bus import MessageBus, Channel

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("EMERGENCY_KILL")

async def trigger_cli_kill():
    logger.critical("!!! EMERGENCY KILL SWITCH TRIGGERED VIA CLI !!!")
    bus = MessageBus()
    connected = await bus.connect()
    
    payload = {
        "command": "KILL_ALL_POSITIONS",
        "by": "CLI_OPERATOR",
        "timestamp": time.time()
    }
    
    if connected:
        await bus.publish(Channel.SYSTEM_ALERTS, payload, source="CLI_Emergency")
        logger.info("Emergency kill signal broadcasted to Redis channel 'system:alerts'.")
        await asyncio.sleep(1.0)
        await bus.close()
    else:
        logger.warning("Redis bus offline. Local emergency order cancellation requires running execution container.")
    
    logger.info("Kill switch sequence complete.")

if __name__ == "__main__":
    confirm = input("Are you SURE you want to close all positions and halt trading? (yes/no): ").strip().lower()
    if confirm == "yes":
        asyncio.run(trigger_cli_kill())
    else:
        print("Kill switch aborted.")
