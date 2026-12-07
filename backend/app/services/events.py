"""Dual-mode live event bus (in-process asyncio queues + persistent Redis Pub/Sub)."""
from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from app.config import settings


class EventBus:
    """Broadcasts job progress events and live logs to active WebSocket/SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = defaultdict(list)
        self._redis_pub: Any = None

    def _get_redis_pub(self) -> Any:
        if self._redis_pub is None:
            import redis

            self._redis_pub = redis.Redis.from_url(settings.redis_url, socket_timeout=2, socket_keepalive=True)
        return self._redis_pub

    def publish_sync(self, project_id: int, payload: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(project_id, []))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except RuntimeError:
                pass

        if settings.runner_mode == "celery":
            try:
                self._get_redis_pub().publish(f"oraraksha:project:{project_id}", json.dumps(payload))
            except Exception:
                self._redis_pub = None

    async def subscribe(self, project_id: int) -> AsyncIterator[dict[str, Any]]:
        if settings.runner_mode == "celery":
            try:
                import redis.asyncio as aioredis

                r = aioredis.from_url(settings.redis_url)
                pubsub = r.pubsub()
                channel = f"oraraksha:project:{project_id}"
                await pubsub.subscribe(channel)
                try:
                    while True:
                        try:
                            msg = await asyncio.wait_for(
                                pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0),
                                timeout=15.0,
                            )
                        except TimeoutError:
                            yield {"type": "heartbeat"}
                            continue
                        if msg and msg.get("data"):
                            yield json.loads(msg["data"])
                finally:
                    await pubsub.unsubscribe(channel)
                    await pubsub.close()
                    await r.aclose()
                return
            except Exception:
                pass

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        entry = (loop, queue)
        with self._lock:
            self._subscribers[project_id].append(entry)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield item
                except TimeoutError:
                    yield {"type": "heartbeat"}
        finally:
            with self._lock:
                if entry in self._subscribers.get(project_id, []):
                    self._subscribers[project_id].remove(entry)


event_bus = EventBus()
