"""Client for Yahoo Finance's unofficial endpoints."""

from .async_client import AsyncClient
from .client import Client
from .events import AsyncEventHooks, Event, EventHooks
from .history import HistoryResult
from .result import Result
from .transport import ResponseError, SessionError, YahooError

__version__ = "3.2.0"
__all__ = [
    "AsyncClient",
    "AsyncEventHooks",
    "Client",
    "Event",
    "EventHooks",
    "HistoryResult",
    "ResponseError",
    "Result",
    "SessionError",
    "YahooError",
]
