"""Single-connection multiplexed server event bus with epoch/seq replay & bounded queues.

Design guarantees (from 方案纠错与实施约束.md):
- Every server process owns a unique `server_epoch` (UUID4 hex).
- Monotonic `seq` counter + bounded history ring buffer (`maxlen=2000`).
- Atomic snapshot/replay alignment under a single lock so subscribing never misses or
  duplicates events across the snapshot window.
- Bounded per-subscriber queues (`maxsize=256`): slow consumers never cause unbounded RAM
  growth; overflow marks the subscriber for an explicit `resync_required` control frame.
"""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import threading
import time
import uuid
from typing import Any, Callable


@dataclass(frozen=True)
class EventEnvelope:
    epoch: str
    seq: int
    ts: float
    instance: str
    topic: str
    payload: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            'epoch': self.epoch,
            'seq': self.seq,
            'ts': self.ts,
            'instance': self.instance,
            'topic': self.topic,
            'payload': self.payload,
        }


@dataclass
class _Subscriber:
    sub_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue
    instances: set[str] | None = None
    topics: set[str] | None = None
    overflowed: bool = False


class ServerEventBus:
    """Thread-safe + asyncio-friendly event bus shared across FastAPI & MainManager."""

    def __init__(self, *, history_size: int = 2000, subscriber_queue_size: int = 256):
        self.epoch: str = uuid.uuid4().hex
        self.history_size = max(16, int(history_size))
        self.subscriber_queue_size = max(8, int(subscriber_queue_size))
        self._lock = threading.Lock()
        self._seq: int = 0
        self._history: deque[EventEnvelope] = deque(maxlen=self.history_size)
        self._subscribers: dict[str, _Subscriber] = {}

    @property
    def current_seq(self) -> int:
        with self._lock:
            return self._seq

    def publish(self, instance: str, topic: str, payload: Any) -> EventEnvelope:
        """Publish an event safely from any thread (uvicorn loop or MainManager thread)."""
        with self._lock:
            self._seq += 1
            envelope = EventEnvelope(
                epoch=self.epoch,
                seq=self._seq,
                ts=time.time(),
                instance=str(instance),
                topic=str(topic),
                payload=payload,
            )
            self._history.append(envelope)
            subs = list(self._subscribers.values())

        for sub in subs:
            if sub.instances is not None and envelope.instance not in sub.instances:
                continue
            if sub.topics is not None and envelope.topic not in sub.topics:
                continue
            self._enqueue(sub, envelope)
        return envelope

    @staticmethod
    def _enqueue(sub: _Subscriber, envelope: EventEnvelope) -> None:
        def _put():
            if sub.overflowed:
                return
            try:
                sub.queue.put_nowait(envelope)
            except asyncio.QueueFull:
                sub.overflowed = True
                # Drain one oldest item so the resync sentinel is guaranteed a slot.
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    sub.queue.put_nowait({
                        'type': 'resync_required',
                        'reason': 'slow_consumer_overflow',
                        'epoch': envelope.epoch,
                        'seq': envelope.seq,
                    })
                except asyncio.QueueFull:
                    pass

        try:
            sub.loop.call_soon_threadsafe(_put)
        except RuntimeError:
            # Subscriber event loop already closed; cleanup happens on unsubscribe.
            pass

    def subscribe(
        self,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
        last_epoch: str | None = None,
        last_seq: int | None = None,
        snapshot_builder: Callable[[], dict[str, Any]] | None = None,
        instances: set[str] | None = None,
        topics: set[str] | None = None,
    ) -> tuple[str, asyncio.Queue, dict[str, Any]]:
        """Atomically register a subscriber and compute exact replay or snapshot at one watermark.

        Returns `(sub_id, queue, handshake_frame)`:
        - If `last_epoch == self.epoch` and `last_seq` is within the history window,
          `handshake_frame` has `type='replay'` with all missed events up to `watermark_seq`.
        - Otherwise, `handshake_frame` has `type='snapshot'` with `snapshot_builder()` at
          the exact `watermark_seq` so no events are lost between snapshot and live stream.
        """
        target_loop = loop or asyncio.get_running_loop()
        sub_id = uuid.uuid4().hex
        queue: asyncio.Queue = asyncio.Queue(maxsize=self.subscriber_queue_size)

        with self._lock:
            watermark_seq = self._seq
            oldest_seq = self._history[0].seq if self._history else watermark_seq + 1
            can_replay = (
                last_epoch == self.epoch
                and last_seq is not None
                and isinstance(last_seq, int)
                and last_seq >= 0
                and last_seq <= watermark_seq
                and (last_seq == watermark_seq or (last_seq + 1) >= oldest_seq)
            )

            if can_replay:
                missed = [
                    ev.to_dict()
                    for ev in self._history
                    if ev.seq > last_seq
                    and (instances is None or ev.instance in instances)
                    and (topics is None or ev.topic in topics)
                ]
                handshake = {
                    'type': 'replay',
                    'epoch': self.epoch,
                    'seq': watermark_seq,
                    'events': missed,
                }
            else:
                snap_data = snapshot_builder() if snapshot_builder is not None else {}
                handshake = {
                    'type': 'snapshot',
                    'epoch': self.epoch,
                    'seq': watermark_seq,
                    'data': snap_data,
                }

            self._subscribers[sub_id] = _Subscriber(
                sub_id=sub_id,
                loop=target_loop,
                queue=queue,
                instances=set(instances) if instances is not None else None,
                topics=set(topics) if topics is not None else None,
            )

        return sub_id, queue, handshake

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            self._subscribers.pop(sub_id, None)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


# Process-wide singleton bus used by FastAPI routers and MainManager.
server_event_bus = ServerEventBus()
