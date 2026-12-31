"""Estimate planned Yahoo calls before submitting work to the Python client."""

from math import ceil

from yahooquery.constants import Interval, Period
from yahooquery.history import windows

from .settings import ServerSettings


class LimitError(Exception):
    """Messages are safe to return directly to the calling agent."""


def check_requests(count: int, settings: ServerSettings) -> None:
    if count > settings.max_upstream_requests:
        raise LimitError("Request budget exceeded. Reduce symbols, dates or metrics.")


def history_budget(
    symbols: int,
    period: Period,
    interval: Interval,
    start: str | int | None,
    end: str | int | None,
    settings: ServerSettings,
) -> None:
    ranges = list(windows(period, interval, start, end))
    check_requests(len(ranges) * symbols, settings)
    # Assume continuous trading. Use the same window planner as both clients.
    if "period1" in ranges[0]:
        seconds = ranges[-1]["period2"] - ranges[0]["period1"]
    elif period == "ytd":
        seconds = 366 * 86400
    else:
        seconds = duration(period, month=31)
    bars = ceil(seconds / duration(interval, month=28)) * symbols
    if bars > settings.max_history_bars:
        raise LimitError(
            "Estimated bar limit exceeded. Shorten the range or use a coarser interval."
        )


def duration(value: str, *, month: int) -> int:
    units = {
        "m": 60,
        "h": 3600,
        "d": 86400,
        "wk": 604800,
        "mo": month * 86400,
        "y": 366 * 86400,
    }
    unit = value.lstrip("0123456789")
    return int(value.removesuffix(unit)) * units[unit]
