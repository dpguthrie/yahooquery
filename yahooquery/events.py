"""Public, immutable HTTP observations. Never expose raw requests or responses."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, TypeVar, get_args
from urllib.parse import urlsplit

EventName = Literal["request", "response", "retry", "rate_limit", "error"]


@dataclass(frozen=True, slots=True)
class Event:
    """A single client HTTP event. Attempts start at one. Times are in seconds."""

    name: EventName
    endpoint: str
    method: str
    attempt: int
    status_code: int | None = None
    elapsed: float | None = None
    delay: float | None = None
    error_type: str | None = None


EventHooks = Mapping[EventName, Sequence[Callable[[Event], None]]]
AsyncEventHooks = Mapping[EventName, Sequence[Callable[[Event], Awaitable[None]]]]
Hook = TypeVar("Hook", bound=Callable)


def validate_hooks(
    hooks: Mapping[EventName, Sequence[Hook]] | None, asynchronous: bool
) -> dict[EventName, tuple[Hook, ...]]:
    if hooks is None:
        return {}
    if not isinstance(hooks, Mapping):
        raise TypeError("event_hooks must be a mapping of names to callback sequences")
    result = {}
    for name, callbacks in hooks.items():
        if name not in get_args(EventName):
            raise ValueError(f"Unknown event hook. Choose from {get_args(EventName)}")
        if not isinstance(callbacks, list | tuple):
            raise TypeError("Supply a list or tuple of callbacks for each event")
        for callback in callbacks:
            is_async = inspect.iscoroutinefunction(
                callback
            ) or inspect.iscoroutinefunction(type(callback).__call__)
            if not callable(callback) or is_async != asynchronous:
                kind = "async" if asynchronous else "synchronous"
                raise TypeError(f"{name} hooks must be {kind} functions")
        result[name] = tuple(callbacks)
    return result


def endpoint_name(url: str) -> str:
    # Only report the fixed route family, never symbols, IDs or query parameters.
    path = urlsplit(url).path
    if "/finance/" in path:
        return path.split("/finance/", 1)[1].removeprefix("premium/").split("/")[0]
    if path == "/v1/test/getcrumb":
        return "crumb"
    if path.startswith("/v2/ratings/"):
        return "ratings"
    return "exchanges" if path.startswith("/kb/") else "home"
