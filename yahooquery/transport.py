"""Session ownership, Yahoo authentication and JSON envelopes."""

from __future__ import annotations

import asyncio
import time
from functools import cached_property
from http import HTTPStatus
from threading import BoundedSemaphore, Lock
from typing import Any

from curl_cffi import requests

BASE = "https://query2.finance.yahoo.com"
HOME = "https://finance.yahoo.com"
AUTH_FAILURES = {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}


class YahooError(Exception):
    """Yahoo rejected a request or could not be reached."""

    def __init__(self, message: str, *, status: int | None = None, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


class SessionError(YahooError):
    """A client-wide failure such as consent, authorization or a rate limit."""


class ResponseError(YahooError):
    """The response did not match the expected Yahoo data structure."""


def decode(response, field: str | None) -> Any:
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        raise ResponseError(f"Expected JSON (HTTP {status})", status=status) from None
    if not isinstance(body, dict):
        raise ResponseError("Expected a JSON object", status=status)
    for key in (field, "finance", None):
        obj = body.get(key) if key else body
        if isinstance(obj, dict) and obj.get("error"):
            error = obj["error"]
            if not isinstance(error, dict):
                raise YahooError(str(error), status=status)
            raise YahooError(
                error.get("description") or error.get("code") or "Yahoo API error",
                status=status,
                code=error.get("code"),
            )
    if not response.ok:
        raise YahooError(f"HTTP {status}", status=status)
    if not field:
        return body
    envelope = body.get(field)
    if not isinstance(envelope, dict) or "result" not in envelope:
        raise ResponseError(f"Missing {field}.result", status=status)
    return envelope["result"]


def mapping(value: object, field: str) -> dict:
    """Validate nested objects before accessing provider-defined fields."""
    if not isinstance(value, dict):
        raise ResponseError(f"Expected an object for {field}")
    return value


def records(result: Any) -> list[dict]:
    """Handle both singleton objects and lists without dropping rows."""
    if result is None:
        return []
    if isinstance(result, dict):
        return [result]
    if isinstance(result, list) and all(isinstance(row, dict) for row in result):
        return result
    raise ResponseError("Expected an object or list of objects")


def single(result: Any) -> dict:
    rows = records(result)
    if len(rows) > 1:
        raise ResponseError("Expected a single result")
    return rows[0] if rows else {}


class Connection:
    sleep = staticmethod(time.sleep)

    def __init__(self, session: requests.Session | None, workers: int):
        self.owned = session is None
        self.lock = Lock()
        self.probe = Lock()
        self.slots = BoundedSemaphore(workers)
        self._closed = False
        self._session = (
            requests.Session(impersonate="chrome") if session is None else session
        )

    def request(self, method, url, **kwargs):
        if self._closed:
            raise SessionError("Client is closed")
        return self._session.request(method, url, **kwargs)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.owned:
            self._session.close()


class AsyncConnection:
    sleep = staticmethod(asyncio.sleep)

    def __init__(self, session: requests.AsyncSession | None, workers: int):
        self.owned = session is None
        self._session = session
        self._workers = workers
        self._closed = False

    # Python 3.9 binds asyncio primitives to the loop at construction.
    @cached_property
    def lock(self):
        return asyncio.Lock()

    @cached_property
    def probe(self):
        return asyncio.Lock()

    @cached_property
    def slots(self):
        return asyncio.Semaphore(self._workers)

    async def request(self, method, url, **kwargs):
        if self._closed:
            raise SessionError("Client is closed")
        if self._session is None:
            self._session = requests.AsyncSession(
                impersonate="chrome", max_clients=self._workers
            )
        return await self._session.request(method, url, **kwargs)

    async def close(self):
        if self._closed:
            return
        self._closed = True
        if self.owned and self._session is not None:
            await self._session.close()
