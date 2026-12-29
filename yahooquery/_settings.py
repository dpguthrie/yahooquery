"""Resolve client defaults once, without changing process-wide configuration."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any, TypeVar, cast
from urllib.parse import urlsplit

import certifi
from curl_cffi import CurlOpt

from .constants import COUNTRIES

T = TypeVar("T")
U = TypeVar("U")
TIMEOUT_PARTS = 2
MIN_TIMEOUT = 0.001


@dataclass(frozen=True)
class _Default:
    variable: str
    fallback: Any
    parse: Callable[[str], Any]

    def __repr__(self) -> str:
        return repr(self.fallback)


def parse_timeout(value: str) -> float | tuple[float, float]:
    if "," not in value:
        return float(value)
    connect, additional = value.split(",")
    return float(connect), float(additional)


def env_default(name: str, fallback: T, parse: Callable[[str], U]) -> T | U:
    # Distinguish omission from an explicit default (including None) in both APIs.
    return cast(T | U, _Default("YAHOOQUERY_" + name.upper(), fallback, parse))


def resolve(value: T, trust_env: bool) -> T:
    if not isinstance(value, _Default):
        return value
    raw = os.environ.get(value.variable) if trust_env else None
    if raw is None:
        return value.fallback
    try:
        return value.parse(raw)
    except ValueError:
        raise ValueError(f"Invalid {value.variable}") from None


def _positive(value: float) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value) and value > 0
    except OverflowError:
        return False


@dataclass(frozen=True)
class Settings:
    country: str
    timeout: float | tuple[float, float]
    workers: int
    retries: int
    max_retry_wait: float
    max_requests_per_second: float | None

    def __post_init__(self):
        if not isinstance(self.country, str) or self.country.lower() not in COUNTRIES:
            raise ValueError("Unknown country")
        if type(self.workers) is not int or self.workers < 1:
            raise ValueError("workers must be positive")
        if type(self.retries) is not int or self.retries < 0:
            raise ValueError("retries must be a non-negative integer")
        if not _positive(self.max_retry_wait):
            raise ValueError("max_retry_wait must be positive and finite")
        rate = self.max_requests_per_second
        if rate is not None and (not _positive(rate) or not isfinite(1 / rate)):
            raise ValueError("max_requests_per_second must be positive and finite")
        parts: tuple[float, ...]
        if isinstance(self.timeout, tuple):
            if len(self.timeout) != TIMEOUT_PARTS:
                raise ValueError("timeout requires a number or a pair")
            parts = self.timeout
        else:
            parts = (self.timeout,)
        if not all(_positive(v) and v >= MIN_TIMEOUT for v in parts):
            raise ValueError("timeout values must be finite and at least 0.001 seconds")


def _validate_proxy(proxy: str) -> None:
    try:
        url = urlsplit(proxy)
        valid = (
            url.scheme in {"http", "https", "socks4", "socks4a", "socks5", "socks5h"}
            and url.hostname
            and url.port != 0
            and url.path in {"", "/"}
            and not url.query
            and not url.fragment
            and not re.search(r"[\s\x00]", proxy)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("proxy must be an HTTP, HTTPS or SOCKS URL")


def session_options(
    supplied: bool,
    trust_env: bool,
    proxy: str | None,
    headers: Mapping[str, str] | None,
) -> dict[str, Any]:
    if supplied:
        if headers is not None or (
            proxy is not None and not isinstance(proxy, _Default)
        ):
            raise ValueError("Configure proxy and headers on the supplied session")
        return {}
    options: dict[str, Any] = {"impersonate": "chrome"}
    if headers is not None:
        if not isinstance(headers, Mapping) or any(
            not isinstance(k, str)
            or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k)
            or not isinstance(v, str)
            or re.search(r"[\x00-\x08\n-\x1f\x7f]", v)
            for k, v in headers.items()
        ):
            raise ValueError("headers must map HTTP header names to valid strings")
        options["headers"] = dict(headers)
    disable_proxy = proxy is None
    proxy = resolve(proxy, trust_env)
    if proxy is not None:
        if not isinstance(proxy, str):
            raise ValueError("proxy must be a URL")
        _validate_proxy(proxy)
        options["proxy"] = proxy
    # Older curl_cffi accepts trust_env but still inherits libcurl's proxy and CA.
    curl_options = {}
    if not trust_env:
        options.update(trust_env=False, verify=certifi.where())
        curl_options[CurlOpt.NOPROXY] = ""
    if disable_proxy or (not trust_env and proxy is None):
        curl_options[CurlOpt.PROXY] = ""
    if curl_options:
        options["curl_options"] = curl_options
    return options
