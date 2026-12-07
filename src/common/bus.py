"""
Asynchronous Inter-Agent Message Bus via Redis 7 Pub/Sub.

Handles typed messages between Scanner, Strategy Agents, Risk Engine, Execution Engine,
Learning Engine, and WebSocket Web Gateway.
"""

import os
import json
import asyncio
import logging
from enum import Enum
from typing import Dict, Any, Optional, Callable, Awaitable
from pydantic import BaseModel, Field

try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None

logger = logging.getLogger("MessageBus")

class Channel(str, Enum):
    MARKET_TICKS = "market:ticks"
    MARKET_CANDLES = "market:candles"
    SIGNALS_UNVERIFIED = "signals:unverified"
    ORDERS_AUTHORIZED = "orders:authorized"
    ORDERS_EXECUTED = "orders:executed"
    ORDERS_CLOSED = "orders:closed"
    STRATEGY_REPUTATION = "strategy:reputation"
    SYSTEM_ALERTS = "system:alerts"
    SYSTEM_HEARTBEATS = "system:heartbeats"


class MessagePayload(BaseModel):
    source: str
    timestamp: float
    data: Dict[str, Any]


class MessageBus:
    """Async Redis Pub/Sub Event Bus with automatic reconnection and fallback."""

    def __init__(self, redis_url: Optional[str] = None):
        self.redis_url = redis_url or os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.client: Optional[Any] = None
        self._is_connected = False
        self._sub_tasks = []

    async def connect(self) -> bool:
        if aioredis is None:
            logger.warning("[BUS] redis package not installed. Running in mock local bus mode.")
            return False

        candidate_urls = []
        if self.redis_url:
            candidate_urls.append(self.redis_url)
        env_url = os.getenv("REDIS_URL")
        if env_url and env_url not in candidate_urls:
            candidate_urls.append(env_url)
        for fallback in ["redis://redis:6379/0", "redis://trade-redis:6379/0", "redis://127.0.0.1:6379/0"]:
            if fallback not in candidate_urls:
                candidate_urls.append(fallback)

        for url in candidate_urls:
            try:
                client = aioredis.from_url(
                    url,
                    decode_responses=True,
                    socket_timeout=3.0,
                    socket_connect_timeout=3.0,
                    retry_on_timeout=True
                )
                await client.ping()
                self.client = client
                self.redis_url = url
                self._is_connected = True
                logger.info(f"[BUS] Connected to Redis at {url}")
                return True
            except Exception as e:
                logger.debug(f"[BUS] Could not connect to {url}: {e}")

        logger.warning("[BUS] Could not connect to Redis at any candidate URL. Running in fallback mode.")
        self._is_connected = False
        return False

    async def publish(self, channel: Channel, data: Dict[str, Any], source: str = "agent"):
        """Publish a typed JSON message to a channel."""
        import time
        msg = MessagePayload(source=source, timestamp=time.time(), data=data)
        serialized = msg.model_dump_json()

        if self._is_connected and self.client:
            try:
                await self.client.publish(channel.value, serialized)
            except Exception as e:
                logger.error(f"[BUS] Error publishing to {channel.value}: {e}")
        else:
            logger.debug(f"[BUS-LOCAL-FALLBACK] {channel.value} <- {data}")

    async def subscribe(self, channel: Channel, handler: Callable[[Dict[str, Any]], Awaitable[None]]):
        """Subscribe to a channel and execute async handler for each message."""
        if not self._is_connected or not self.client:
            logger.warning(f"[BUS] Cannot subscribe to {channel.value}: Redis not connected.")
            return

        pubsub = self.client.pubsub()
        await pubsub.subscribe(channel.value)

        async def _listener():
            try:
                while True:
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if msg and msg.get("data"):
                        try:
                            parsed = json.loads(msg["data"])
                            await handler(parsed.get("data", {}))
                        except Exception as err:
                            logger.error(f"[BUS] Handler error on {channel.value}: {err}")
                    await asyncio.sleep(0.01)
            except asyncio.CancelledError:
                await pubsub.unsubscribe(channel.value)

        task = asyncio.create_task(_listener())
        self._sub_tasks.append(task)
        return task

    async def close(self):
        for task in self._sub_tasks:
            task.cancel()
        if self.client:
            await self.client.close()
        self._is_connected = False
