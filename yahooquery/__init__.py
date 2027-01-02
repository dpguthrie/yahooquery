"""Client for Yahoo Finance's unofficial endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._cache import MemoryCache
from .async_client import AsyncClient
from .catalog import (
    financial_metrics,
    metric_children,
    metric_info,
    metric_parents,
    predefined_screeners,
    quote_fields,
    screener_fields,
    summary_modules,
)
from .client import Client
from .data import Names
from .discovery import screener_schema
from .events import AsyncEventHooks, Event, EventHooks
from .financials import FinancialResult
from .history import HistoryResult
from .result import Coverage, Result
from .screening import Screen, ScreenError, ScreenResult, screen_fields, screen_values
from .screens import ETF, Equity, MutualFund
from .transport import ResponseError, SessionError, YahooError

if TYPE_CHECKING:
    from .streaming import QuoteStream


def stream_quotes(symbols: Names, *, retries: int = 2) -> QuoteStream:
    """Create an async quote stream. Requires the optional stream extra."""
    try:
        from .streaming import QuoteStream
    except ImportError as exc:
        raise ImportError("Install yahooquery[stream] to stream quotes") from exc
    return QuoteStream(symbols, retries=retries)


__version__ = "3.13.0"
__all__ = [
    "ETF",
    "AsyncClient",
    "AsyncEventHooks",
    "Client",
    "Coverage",
    "Equity",
    "Event",
    "EventHooks",
    "FinancialResult",
    "HistoryResult",
    "MemoryCache",
    "MutualFund",
    "ResponseError",
    "Result",
    "Screen",
    "ScreenError",
    "ScreenResult",
    "SessionError",
    "YahooError",
    "financial_metrics",
    "metric_children",
    "metric_info",
    "metric_parents",
    "predefined_screeners",
    "quote_fields",
    "screen_fields",
    "screen_values",
    "screener_fields",
    "screener_schema",
    "stream_quotes",
    "summary_modules",
]
