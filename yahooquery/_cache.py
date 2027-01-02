"""Client-local reuse of completed reads and requests already in progress."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Any

from ._settings import _positive
from .transport import SessionError


@dataclass(frozen=True, slots=True)
class MemoryCache:
    """Per-client policy. Zero TTL shares only concurrent reads."""

    ttl: float
    max_entries: int = 128

    def __post_init__(self):
        if type(self.ttl) not in (int, float) or (self.ttl and not _positive(self.ttl)):
            raise ValueError("ttl must be finite and non-negative")
        if type(self.max_entries) is not int or self.max_entries < 1:
            raise ValueError("max_entries must be a positive integer")


class Cache:
    def __init__(self, policy: MemoryCache):
        if not isinstance(policy, MemoryCache):
            raise ValueError("cache must be a MemoryCache or None")
        self.policy = policy
        self._lock = Lock()
        self._pending: dict[tuple, Future] = {}
        self._entries: OrderedDict[tuple, tuple[float, Future]] = OrderedDict()
        self._closed = False

    def reserve(self, key: tuple) -> tuple[Future, bool]:
        with self._lock:
            if self._closed:
                raise SessionError("Client is closed")
            if key in self._entries:
                expires, future = self._entries.pop(key)
                if monotonic() < expires:
                    self._entries[key] = expires, future
                    return future, False
            if key in self._pending:
                return self._pending[key], False
            future = self._pending[key] = Future()
            # Cancelling one asyncio waiter must not cancel a shared request.
            future.set_running_or_notify_cancel()
            return future, True

    def finish(self, key: tuple, store: bool) -> None:
        with self._lock:
            future = self._pending.pop(key)
            if store and self.policy.ttl and not self._closed:
                self._entries[key] = monotonic() + self.policy.ttl, future
                if len(self._entries) > self.policy.max_entries:
                    self._entries.popitem(last=False)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._entries.clear()


def wait_for_read(future: Future) -> Any:
    return future.result()


async def async_wait_for_read(future: Future) -> Any:
    if future.done():
        return future.result()
    return await asyncio.wrap_future(future)
