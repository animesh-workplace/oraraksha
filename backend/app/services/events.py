"""Dual-mode live event bus (in-process asyncio queues + optional Redis Pub/Sub)."""
from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from app.config import settings


class EventBus:
    """Broadcasts job progress events to active SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = defaultdict(list)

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
                import redis

                client = redis.Redis.from_url(settings.redis_url, socket_timeout=2)
                client.publish(f"oraraksha:project:{project_id}", json.dumps(payload))
                client.close()
            except Exception:
                pass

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
                        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=10.0)
                        if msg and msg.get("data"):
                            yield json.loads(msg["data"])
                        else:
                            yield {"type": "heartbeat"}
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
                    item = await asyncio.wait_for(queue.get(), timeout=10.0)
                    yield item
                except TimeoutError:
                    yield {"type": "heartbeat"}
        finally:
            with self._lock:
                if entry in self._subscribers.get(project_id, []):
                    self._subscribers[project_id].remove(entry)


event_bus = EventBus()
