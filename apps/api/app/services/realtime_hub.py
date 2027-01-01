"""
Shaliach AI — Lightweight Real-Time Event Hub (Single-Shared Redis Pub/Sub -> Local SSE Queues).
Uses ONE shared Redis Pub/Sub listener across the entire API process and fans out
events to connected browser SSE queues, preventing Redis connection pool exhaustion.
"""

import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import AsyncGenerator, Any

from fastapi import Request

from ..redis_client import get_redis

logger = logging.getLogger("shaliach.realtime")

REALTIME_CHANNEL = "shaliach:realtime:events"
_local_subscribers: set[asyncio.Queue] = set()
_listener_task: asyncio.Task | None = None
_listener_lock: asyncio.Lock | None = None


def _get_lock() -> asyncio.Lock:
    global _listener_lock
    if _listener_lock is None:
        _listener_lock = asyncio.Lock()
    return _listener_lock


def _broadcast_local(encoded: str) -> None:
    for q in list(_local_subscribers):
        try:
            if q.full():
                try:
                    q.get_nowait()
                except Exception:
                    pass
            q.put_nowait(encoded)
        except Exception:
            pass


async def _redis_pubsub_loop() -> None:
    """Single shared Redis Pub/Sub listener feeding all local SSE subscribers."""
    while _local_subscribers:
        pubsub = None
        try:
            redis = get_redis()
            pubsub = redis.pubsub()
            await pubsub.subscribe(REALTIME_CHANNEL)
            while _local_subscribers:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=2.0)
                if msg and msg.get("data"):
                    raw = msg["data"]
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8")
                    _broadcast_local(raw)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Redis pubsub listener reconnecting: {e}")
            await asyncio.sleep(2.0)
        finally:
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(REALTIME_CHANNEL)
                    await pubsub.close()
                except Exception:
                    pass


async def _ensure_listener() -> None:
    global _listener_task
    async with _get_lock():
        if _listener_task is None or _listener_task.done():
            _listener_task = asyncio.create_task(_redis_pubsub_loop())


async def shutdown_realtime_hub() -> None:
    global _listener_task
    if _listener_task is not None and not _listener_task.done():
        _listener_task.cancel()
        try:
            await _listener_task
        except asyncio.CancelledError:
            pass
    _listener_task = None


async def publish_realtime_event(event_type: str, payload: dict[str, Any]) -> None:
    """Publish a real-time UI event across Redis (for worker -> API) and local SSE queues."""
    envelope = {
        "type": event_type,
        "payload": payload,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    encoded = json.dumps(envelope, default=str)

    # Publish on Redis so the shared listener (and any worker-originated events) fans out once.
    # If Redis is unreachable, fall back directly to local SSE queues.
    try:
        redis = get_redis()
        await redis.publish(REALTIME_CHANNEL, encoded)
    except Exception as e:
        logger.debug(f"Redis publish skipped, broadcasting locally: {e}")
        _broadcast_local(encoded)


async def subscribe_realtime_events(request: Request | None = None) -> AsyncGenerator[str, None]:
    """Async generator yielding Server-Sent Events (SSE) payloads."""
    local_q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _local_subscribers.add(local_q)
    await _ensure_listener()

    try:
        while True:
            if request is not None and await request.is_disconnected():
                break
            try:
                raw_local = await asyncio.wait_for(local_q.get(), timeout=10.0)
                yield f"data: {raw_local}\n\n"
            except asyncio.TimeoutError:
                if request is not None and await request.is_disconnected():
                    break
                yield ": heartbeat\n\n"
    finally:
        _local_subscribers.discard(local_q)
