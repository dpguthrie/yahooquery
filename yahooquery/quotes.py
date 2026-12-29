"""Index Yahoo's two native multi-symbol responses without guessing identity."""

from __future__ import annotations

from typing import Union

from .data import validate_fields
from .transport import ResponseError, single

QUOTE_SCHEMA = {
    "quoteType": str,
    "currency": str,
    "regularMarketPrice": float,
    "regularMarketVolume": int,
    "regularMarketTime": int,
}

Batch = dict[str, Union[dict, ResponseError]]


def _store(found: Batch, symbol: str, value: dict | ResponseError) -> None:
    if symbol in found and found[symbol] != value:
        found[symbol] = ResponseError(f"Conflicting responses for {symbol}")
    else:
        found[symbol] = value


def quotes_by_symbol(response: object) -> Batch:
    found: Batch = {}
    for row in response if isinstance(response, list) else [response]:
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            # Unidentifiable rows cannot be assigned by position. Missing keys fail
            # during reconciliation, leaving every identifiable sibling intact.
            continue
        symbol = symbol.strip().upper()
        try:
            validate_fields(row, QUOTE_SCHEMA)
        except ResponseError as exc:
            _store(found, symbol, exc)
        else:
            _store(found, symbol, {**row, "symbol": symbol})
    return found


def validation_by_symbol(response: object) -> Batch:
    found: Batch = {}
    for key, valid in single(response).items():
        if not isinstance(key, str):
            continue
        symbol = key.upper()
        if isinstance(valid, bool):
            _store(found, symbol, {"valid": valid})
        else:
            _store(
                found, symbol, ResponseError(f"Invalid validation flag for {symbol}")
            )
    return found
