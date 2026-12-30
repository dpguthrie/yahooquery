"""Client for Yahoo Finance's unofficial endpoints."""

from .async_client import AsyncClient
from .catalog import (
    financial_metrics,
    predefined_screeners,
    quote_fields,
    screener_fields,
    summary_modules,
)
from .client import Client
from .discovery import screener_schema
from .events import AsyncEventHooks, Event, EventHooks
from .financials import FinancialResult
from .history import HistoryResult
from .result import Result
from .transport import ResponseError, SessionError, YahooError

__version__ = "3.5.0"
__all__ = [
    "AsyncClient",
    "AsyncEventHooks",
    "Client",
    "Event",
    "EventHooks",
    "FinancialResult",
    "HistoryResult",
    "ResponseError",
    "Result",
    "SessionError",
    "YahooError",
    "financial_metrics",
    "predefined_screeners",
    "quote_fields",
    "screener_fields",
    "screener_schema",
    "summary_modules",
]
