"""Bounded scheduling for independent symbol requests."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
from typing import TypeVar

from .transport import SessionError

K = TypeVar("K")
T = TypeVar("T")
AsyncFetch = Callable[[K], Awaitable[T]]
Fetch = Callable[[K], T]


class AsyncScheduler:
    def __init__(self, workers: int):
        self.workers = workers

    def close(self) -> None:
        """Async tasks are already drained by each call."""

    async def collect(
        self, keys: list[str], request: AsyncFetch[str, T]
    ) -> dict[str, T]:
        workers = min(len(keys), self.workers)
        if workers == 1:
            return {name: await request(name) for name in keys}

        remaining = iter(keys)
        results = {}

        failed = False

        async def consume():
            nonlocal failed
            for name in remaining:
                if failed:
                    return
                try:
                    results[name] = await request(name)
                except BaseException:
                    # Other workers may run before gather propagates the failure.
                    failed = True
                    raise

        tasks = [asyncio.create_task(consume()) for _ in range(workers)]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            # A failed gather does not automatically cancel its other tasks.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        return results


class Scheduler:
    """Keep curl_cffi's thread-local connections warm across calls."""

    def __init__(self, workers: int):
        self.workers = workers
        self._pool = ThreadPoolExecutor(workers)
        self._closed = False

    def close(self) -> None:
        self._closed = True
        self._pool.shutdown(wait=True)

    def collect(self, keys: list[str], request: Fetch[str, T]) -> dict[str, T]:
        if self._closed:
            raise SessionError("Client is closed")
        if self.workers == 1 or len(keys) == 1:
            return {name: request(name) for name in keys}

        remaining = iter(keys)
        results = {}
        pending = {}
        try:
            for name in islice(remaining, self.workers):
                pending[self._pool.submit(request, name)] = name
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                # Check all completed requests for fatal errors before refilling.
                for future in done:
                    results[pending.pop(future)] = future.result()
                for name in islice(remaining, len(done)):
                    pending[self._pool.submit(request, name)] = name
        finally:
            if pending:
                for future in pending:
                    future.cancel()
                wait(pending)
        return results
