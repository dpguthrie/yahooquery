"""Client for Yahoo Finance's unofficial endpoints."""

from .async_client import AsyncClient
from .client import Client
from .history import HistoryResult
from .result import Result
from .transport import ResponseError, SessionError, YahooError

__version__ = "3.0.0"
__all__ = [
    "AsyncClient",
    "Client",
    "HistoryResult",
    "ResponseError",
    "Result",
    "SessionError",
    "YahooError",
]
