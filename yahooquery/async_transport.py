"""Yahoo session authentication and request handling."""

from __future__ import annotations

from http import HTTPStatus
from math import isfinite
from typing import Any, Literal
from urllib.parse import urlsplit

from curl_cffi import requests

from ._retry import MAX_WAIT, TRANSIENT, RateLimit, retry_delay
from .constants import COUNTRIES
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
        country: str,
        session: requests.AsyncSession | None,
        timeout: float,
        workers: int,
        retries: int,
    ):
        if country.lower() not in COUNTRIES:
            raise ValueError(f"Unknown country: {country}")
        if type(retries) is not int or retries < 0:
            raise ValueError("retries must be a non-negative integer")
        if type(timeout) not in (int, float) or not isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self.locale = COUNTRIES[country.lower()].copy()
        self.timeout = timeout
        self.retries = retries
        self._rate = RateLimit()
        self._connection = AsyncConnection(session, workers)
        self._crumb = None

    async def close(self) -> None:
        await self._connection.close()

    async def _send(self, method: str, url: str, attempt: int, **kwargs):
        response = await self._connection.request(
            method, url, timeout=self.timeout, **kwargs
        )
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            delay = retry_delay(attempt, response.headers.get("Retry-After"))
            self._rate.pause(delay, exhausted=attempt == self.retries)
            if attempt == self.retries or delay > MAX_WAIT:
                raise SessionError(
                    "Yahoo rate limit exceeded", status=response.status_code
                )
        return response

    async def _attempt(self, method: str, url: str, attempt: int, **kwargs):
        async with self._connection.slots:
            if self._rate.remaining() is not None:
                # After a 429 only one request probes the service. Other callers
                # recheck the deadline, including any later Retry-After headers.
                async with self._connection.probe:
                    wait = self._rate.remaining()
                    if wait is not None:
                        while wait:
                            await self._connection.sleep(wait)
                            wait = self._rate.remaining()
                        response = await self._send(method, url, attempt, **kwargs)
                        if response.status_code != HTTPStatus.TOO_MANY_REQUESTS:
                            self._rate.resume()
                        return response
            return await self._send(method, url, attempt, **kwargs)

    async def request(self, method: str, url: str, **kwargs):
        """All current endpoints are reads, including visualization POSTs."""
        for attempt in range(self.retries + 1):
            try:
                response = await self._attempt(method, url, attempt, **kwargs)
            except requests.RequestsError as exc:
                if attempt == self.retries or not isinstance(
                    exc, requests.exceptions.Timeout
                ):
                    # Never expose the original URL, which can contain a crumb.
                    raise YahooError(
                        f"Yahoo request failed ({type(exc).__name__})"
                    ) from None
                delay = retry_delay(attempt)
            else:
                if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
                    continue
                if response.status_code not in TRANSIENT or attempt == self.retries:
                    return response
                delay = retry_delay(attempt, response.headers.get("Retry-After"))
                if delay > MAX_WAIT:
                    return response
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
        response = await self.request(method, url, params=query, json=payload)
        if auth and response.status_code in AUTH_FAILURES:
            query = {**query, "crumb": await self._authenticate(query.get("crumb"))}
            response = await self.request(method, url, params=query, json=payload)
        try:
            return decode(response, field)
        except YahooError as exc:
            if (
                exc.status in AUTH_FAILURES
                or exc.status == HTTPStatus.TOO_MANY_REQUESTS
            ):
                raise SessionError(str(exc), status=exc.status, code=exc.code) from exc
            raise
