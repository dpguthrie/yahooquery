"""Retry timing for read-only Yahoo requests. No sleeps under the state lock."""

from __future__ import annotations

import random
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from threading import Lock

from .transport import SessionError

MAX_WAIT = 30
TRANSIENT = {502, 503, 504}


def retry_delay(attempt: int, header: object = None) -> float:
    """Use Retry-After seconds or an HTTP date, otherwise jitter exponential delays."""
    if isinstance(header, str):
        value = header.strip()
        try:
            if value.isascii() and value.isdecimal():
                return float(value)
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, when.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    ceiling = min(MAX_WAIT, 0.5 * 2 ** min(attempt, 6))
    return random.uniform(ceiling / 2, ceiling)


class RateLimit:
    """Share one cooldown across simultaneous requests, including overlapping calls."""

    def __init__(self):
        self._lock = Lock()
        self._until = 0.0
        self._exhausted = False

    def pause(self, delay: float, *, exhausted: bool) -> None:
        with self._lock:
            now = time.monotonic()
            self._exhausted = exhausted or (self._exhausted and now < self._until)
            self._until = max(self._until, now + delay)

    def remaining(self) -> float | None:
        with self._lock:
            if not self._until:
                return None
            wait = self._until - time.monotonic()
            if wait > MAX_WAIT or (self._exhausted and wait > 0):
                raise SessionError("Yahoo rate limit is still active", status=429)
            return max(0.0, wait)

    def resume(self) -> None:
        with self._lock:
            # An in-flight request may have extended the cooldown during the probe.
            if self._until <= time.monotonic():
                self._until = 0.0
                self._exhausted = False
