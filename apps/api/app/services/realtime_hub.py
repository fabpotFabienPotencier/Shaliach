"""
Shaliach AI — Lightweight Real-Time Event Hub (Redis Pub/Sub + In-Memory SSE).
Broadcasts live incoming messages, WhatsApp delivery/read status updates,
incoming call notifications, and AI escalation alerts without adding new infra.
"""

import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import AsyncGenerator, Any

from ..redis_client import get_redis

logger = logging.getLogger("shaliach.realtime")

REALTIME_CHANNEL = "shaliach:realtime:events"
_local_subscribers: set[asyncio.Queue] = set()


async def publish_realtime_event(event_type: str, payload: dict[str, Any]) -> None:
    """Publish a real-time UI event across Redis (for worker -> API) and local SSE queues."""
    envelope = {
        "type": event_type,
        "payload": payload,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    encoded = json.dumps(envelope, default=str)

    # Notify in-process subscribers immediately
    for q in list(_local_subscribers):
        try:
            q.put_nowait(encoded)
        except Exception:
            pass

    # Also publish on Redis so background ARQ worker events reach API SSE clients
    try:
        redis = get_redis()
        await redis.publish(REALTIME_CHANNEL, encoded)
    except Exception as e:
        logger.debug(f"Redis publish skipped: {e}")


async def subscribe_realtime_events() -> AsyncGenerator[str, None]:
    """Async generator yielding Server-Sent Events (SSE) payloads."""
    local_q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _local_subscribers.add(local_q)

    pubsub = None
    try:
        try:
            redis = get_redis()
            pubsub = redis.pubsub()
            await pubsub.subscribe(REALTIME_CHANNEL)
        except Exception as e:
            logger.debug(f"Redis pubsub fallback to local queue: {e}")
            pubsub = None

        while True:
            if pubsub is not None:
                try:
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if msg and msg.get("data"):
                        raw = msg["data"]
                        if isinstance(raw, bytes):
                            raw = raw.decode("utf-8")
                        yield f"data: {raw}\n\n"
                        continue
                except Exception:
                    pass

            try:
                raw_local = await asyncio.wait_for(local_q.get(), timeout=15.0)
                yield f"data: {raw_local}\n\n"
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
    finally:
        _local_subscribers.discard(local_q)
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(REALTIME_CHANNEL)
                await pubsub.close()
            except Exception:
                pass
