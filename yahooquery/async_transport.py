"""Yahoo session authentication and request handling."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from http import HTTPStatus
from inspect import iscoroutinefunction
from time import perf_counter
from typing import Any, Literal
from urllib.parse import urlsplit

from curl_cffi import requests

from ._retry import TRANSIENT, RateLimit, retry_delay
from ._settings import Settings
from .constants import COUNTRIES
from .events import AsyncEventHooks, Event, EventName, endpoint_name, validate_hooks
from .transport import (
    AUTH_FAILURES,
    BASE,
    HOME,
    AsyncConnection,
    SessionError,
    YahooError,
    decode,
)


class AsyncTransport:
    def __init__(
        self,
        settings: Settings,
        session: requests.AsyncSession | None,
        options: dict,
        event_hooks: AsyncEventHooks | None,
    ):
        self._hooks = validate_hooks(event_hooks, iscoroutinefunction(self._emit))
        self.locale = COUNTRIES[settings.country.lower()].copy()
        self.timeout = settings.timeout
        self.retries = settings.retries
        self.max_wait = settings.max_retry_wait
        self._rate = RateLimit(self.max_wait, settings.max_requests_per_second)
        self._connection = AsyncConnection(session, settings.workers, options)
        self._crumb = None

    async def close(self) -> None:
        await self._connection.close()

    async def _emit(self, event: Event, name: EventName, **changes) -> None:
        for callback in self._hooks.get(name, ()):
            try:
                await callback(replace(event, name=name, **changes))
            except Exception:
                # Callback exceptions may contain sensitive data. Never log them.
                logging.getLogger("yahooquery").warning("Failed %s hook", name)

    async def _send(self, event: Event, url: str, **kwargs):
        start = perf_counter()
        response = await self._connection.request(
            event.method, url, timeout=self.timeout, **kwargs
        )
        status = response.status_code
        elapsed = perf_counter() - start
        delay = None
        if status in TRANSIENT or status == HTTPStatus.TOO_MANY_REQUESTS:
            delay = retry_delay(
                event.attempt - 1, response.headers.get("Retry-After"), self.max_wait
            )
            if status == HTTPStatus.TOO_MANY_REQUESTS:
                self._rate.pause(delay, exhausted=event.attempt > self.retries)
        await self._emit(event, "response", status_code=status, elapsed=elapsed)
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            await self._emit(event, "rate_limit", status_code=status, delay=delay)
        return response, delay

    async def _attempt(self, event: Event, url: str, **kwargs):
        async with self._connection.slots:
            # Slow callbacks must not bunch up HTTP starts after pacing.
            await self._emit(event, "request")
            while True:
                if self._rate.remaining() is not None:
                    # One probe after a 429. Recheck both clocks after every sleep.
                    async with self._connection.probe:
                        wait = self._rate.remaining()
                        if wait is None:
                            continue
                        while wait := self._rate.remaining() or self._rate.pace():
                            await self._connection.sleep(wait)
                        response, delay = await self._send(event, url, **kwargs)
                        if response.status_code != HTTPStatus.TOO_MANY_REQUESTS:
                            self._rate.resume()
                        return response, delay
                wait = self._rate.pace()
                if not wait:
                    return await self._send(event, url, **kwargs)
                await self._connection.sleep(wait)

    async def request(
        self, method: str, url: str, *, refreshable: bool = False, **kwargs
    ):
        """All current endpoints are reads, including visualization POSTs."""
        endpoint = endpoint_name(url)
        for attempt in range(1, self.retries + 2):
            event = Event("request", endpoint, method, attempt)
            try:
                response, delay = await self._attempt(event, url, **kwargs)
            except SessionError as exc:
                await self._emit(
                    event, "error", status_code=exc.status, error_type="SessionError"
                )
                raise
            except requests.RequestsError as exc:
                kind = type(exc).__name__
                if attempt > self.retries or not isinstance(
                    exc, requests.exceptions.Timeout
                ):
                    await self._emit(event, "error", error_type=kind)
                    raise YahooError(f"Yahoo request failed ({kind})") from None
                delay = retry_delay(attempt - 1, max_wait=self.max_wait)
                await self._emit(event, "retry", error_type=kind, delay=delay)
            else:
                status = response.status_code
                if refreshable and status in AUTH_FAILURES:
                    await self._emit(event, "retry", status_code=status, delay=0.0)
                    return response
                if delay is None or attempt > self.retries or delay > self.max_wait:
                    if not response.ok:
                        await self._emit(event, "error", status_code=status)
                    if status == HTTPStatus.TOO_MANY_REQUESTS:
                        raise SessionError("Yahoo rate limit exceeded", status=status)
                    return response
                await self._emit(event, "retry", status_code=status, delay=delay)
                if status == HTTPStatus.TOO_MANY_REQUESTS:
                    continue
            await self._connection.sleep(delay)
        raise AssertionError("Retry budget exhausted without a response")

    async def _authenticate(self, stale: str | None = None) -> str:
        async with self._connection.lock:
            if self._crumb is not None and self._crumb != stale:
                return self._crumb
            self._crumb = None
            if self._connection.owned:
                home = await self.request("GET", HOME)
                if "consent" in urlsplit(home.url).netloc:
                    raise SessionError("Consent required. Supply a consented session.")
                if not home.ok:
                    raise SessionError("Session setup failed", status=home.status_code)
            response = await self.request("GET", BASE + "/v1/test/getcrumb")
            token = response.text.strip()
            if not response.ok or not token or "<" in token or len(token.split()) != 1:
                raise SessionError("Invalid Yahoo crumb", status=response.status_code)
            self._crumb = token
            return token

    async def query(
        self,
        path: str,
        field: str | None = "finance",
        *,
        auth: bool | Literal["on_denial"] = False,
        payload: dict | None = None,
        host: str = BASE,
        **params,
    ) -> Any:
        query = {
            k: str(v).lower() if isinstance(v, bool) else v
            for k, v in {**self.locale, **params}.items()
            if v is not None
        }
        if auth is True or (auth == "on_denial" and self._crumb is not None):
            query["crumb"] = await self._authenticate()
        method = "POST" if payload is not None else "GET"
        url = host + path
        # Yahoo treats escaped Unicode literally for Software—Application.
        body: dict[str, Any] = {}
        if payload is not None:
            body = {
                "data": json.dumps(
                    payload, ensure_ascii=False, allow_nan=False
                ).encode(),
                "headers": {"Content-Type": "application/json"},
            }
        response = await self.request(
            method, url, refreshable=bool(auth), params=query, **body
        )
        if auth and response.status_code in AUTH_FAILURES:
            query = {**query, "crumb": await self._authenticate(query.get("crumb"))}
            response = await self.request(method, url, params=query, **body)
        try:
            return decode(response, field)
        except YahooError as exc:
            if (
                exc.status in AUTH_FAILURES
                or exc.status == HTTPStatus.TOO_MANY_REQUESTS
            ):
                raise SessionError(str(exc), status=exc.status, code=exc.code) from exc
            raise
