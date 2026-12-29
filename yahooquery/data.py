"""Conversions shared by endpoint methods. All timestamps use explicit time zones."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from datetime import date, datetime, timezone
from math import isfinite
from typing import Union
from urllib.parse import quote

from .constants import MODULES_DICT
from .transport import ResponseError, mapping, records, single

Date = Union[str, date, int]
Names = Union[str, Iterable[str]]


def names(values: Names) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[,\s]+", values.strip())
    if not isinstance(values, Iterable):
        raise ValueError("Expected a name or iterable of names")
    result = list(values)
    if not result or any(not isinstance(v, str) or not v.strip() for v in result):
        raise ValueError("Expected one or more nonempty names")
    return list(dict.fromkeys(v.strip() for v in result))


def symbol_names(values: Names) -> list[str]:
    symbols = list(dict.fromkeys(s.upper() for s in names(values)))
    if any(s in {".", ".."} or "," in s or len(s.split()) != 1 for s in symbols):
        raise ValueError("Pass each symbol separately")
    return symbols


def check_symbol(symbol: str, source: dict, key: str = "symbol") -> None:
    """Validate only the identifier for the requested instrument, never child rows."""
    if key not in source:
        return
    value = source[key]
    if not isinstance(value, str) or not value.strip():
        raise ResponseError(f"Invalid {key} for {symbol}")
    if value.strip().upper() != symbol:
        raise ResponseError(f"Requested {symbol}, Yahoo returned {value}")


def path_symbol(symbol: str) -> str:
    if not symbol.strip() or symbol in {".", ".."}:
        raise ValueError("Expected a symbol")
    return quote(symbol, safe="")


def epoch(value: Date) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str):
        value = datetime.fromisoformat(value.removesuffix("Z"))
    if not isinstance(value, date):
        raise ValueError("Expected an ISO date, date, datetime or integer Unix seconds")
    if not isinstance(value, datetime):
        value = datetime.combine(value, datetime.min.time())
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def bounds(start: Date | None, end: Date | None) -> tuple[int, int]:
    first = epoch(start) if start is not None else epoch("1942-01-01")
    last = epoch(end) if end is not None else int(time.time())
    if first >= last:
        raise ValueError("start must precede end")
    return first, last


def unwrap(value, dates=(), key=None):
    if isinstance(value, list):
        return [unwrap(item, dates, key) for item in value]
    if isinstance(value, dict):
        if "raw" in value:
            return unwrap(value["raw"], dates, key)
        return {k: unwrap(v, dates, k) for k, v in value.items()}
    if key in dates and isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return value
    return value


def summary_data(data: dict) -> dict:
    return {
        module: unwrap(
            value,
            MODULES_DICT.get(
                module.removesuffix("NonGaap").removesuffix("Gaap"), {}
            ).get("convert_dates", ()),
        )
        for module, value in data.items()
    }


def validate_fields(row: dict, schema: dict[str, type]) -> None:
    """Check declared scalar types without requiring sparse fields to be present."""
    for key, kind in schema.items():
        value = row.get(key)
        if value is None or kind is object:
            continue
        if kind is float:
            if type(value) is int or (type(value) is float and isfinite(value)):
                continue
        elif type(value) is kind:
            continue
        raise ResponseError(f"Invalid {key}")


NEWS_SCHEMA = {
    "uuid": str,
    "title": str,
    "link": str,
    "publisher": str,
    "providerPublishTime": int,
    "relatedTickers": object,
}


OPTION_SCHEMA = {
    "expiration": datetime,
    "optionType": str,
    "contractSymbol": str,
    "strike": float,
    "currency": str,
    "lastPrice": float,
    "change": float,
    "percentChange": float,
    "volume": int,
    "openInterest": int,
    "bid": float,
    "ask": float,
    "contractSize": str,
    "lastTradeDate": datetime,
    "impliedVolatility": float,
    "inTheMoney": bool,
}


def option_rows(chain: dict, symbol: str, expiration: int | None) -> list[dict]:
    check_symbol(symbol, chain, "underlyingSymbol")
    check_symbol(symbol, single(chain.get("quote")))
    rows = []
    for group in records(chain.get("options")):
        for side in ("calls", "puts"):
            for contract in records(group.get(side)):
                if "expiration" in contract and group.get("expirationDate") is not None:
                    if unwrap(contract["expiration"], ()) != unwrap(
                        group["expirationDate"], ()
                    ):
                        raise ResponseError("Conflicting option expiration")
                rows.append(
                    {
                        "expiration": group.get("expirationDate"),
                        **contract,
                        "optionType": side,
                    }
                )
    result = unwrap(rows, {"expiration", "lastTradeDate"})
    for row in result:
        validate_fields(row, OPTION_SCHEMA)
        if (
            expiration is not None
            and row.get("expiration") is not None
            and row["expiration"].timestamp() != expiration
        ):
            raise ResponseError("Unexpected option expiration")
    return result


def _numeric_value(value: object) -> float | int | None:
    if isinstance(value, dict):
        if "raw" not in value:
            raise ResponseError("Missing financial raw value")
        value = value["raw"]
    if isinstance(value, dict):
        if "parsedValue" not in value and "source" not in value:
            raise ResponseError("Missing parsed financial value")
        value = value.get("parsedValue", value.get("source"))
    if isinstance(value, str):
        try:
            value = int(value) if value.lstrip("-").isdigit() else float(value)
        except ValueError as exc:
            raise ResponseError("Invalid financial value") from exc
    if (
        value is None
        or type(value) is int
        or (isinstance(value, float) and isfinite(value))
    ):
        return value
    raise ResponseError("Invalid financial value")


def observation_date(value: object, key: str) -> date:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ResponseError(f"Invalid {key}")


def observation(label: str, point: dict) -> dict:
    row = dict(point, metric=label)
    for key in ("reportedValue", "restatedValue"):
        if key in row:
            row[key] = _numeric_value(row[key])
    for key in ("asOfDate", "sourceDate"):
        if row.get(key) is not None:
            row[key] = observation_date(row[key], key)
    return row


def series_rows(
    symbol: str,
    series: list[dict],
    requested: list[str],
    parse: Callable[[str, dict], dict],
) -> list[dict]:
    """Check each batch against its own request. Preserve sparse observations."""
    rows = []
    allowed = set(requested)
    for item in series:
        if item.get("description"):
            raise ResponseError(item["description"])
        meta = single(item.get("meta"))
        if "symbol" in meta:
            reported = meta["symbol"]
            if isinstance(reported, list):
                if len(reported) != 1:
                    raise ResponseError("Expected a single timeseries symbol")
                reported = reported[0]
            check_symbol(symbol, {"symbol": reported})
        types = meta.get("type")
        if not isinstance(types, list) or len(types) != 1:
            raise ResponseError("Missing timeseries metric")
        metric = types[0]
        if not isinstance(metric, str) or metric not in allowed:
            raise ResponseError(f"Unexpected timeseries metric: {metric}")
        points = item.get(metric)
        if points is None:
            continue
        if not isinstance(points, list):
            raise ResponseError(f"Invalid observations for {metric}")
        for point in points:
            if point is None:
                continue
            if not isinstance(point, dict):
                raise ResponseError(f"Invalid observation for {metric}")
            check_symbol(symbol, point)
            rows.append(parse(metric, point))
    return rows


def exchange_rows(text: str) -> list[dict]:
    from lxml import etree, html

    try:
        document = html.fromstring(text)
    except etree.ParserError as exc:
        raise ResponseError("Invalid exchange page") from exc
    for table in document.xpath("//table"):
        rows = [
            [" ".join(cell.text_content().split()) for cell in row.xpath("./td|./th")]
            for row in table.xpath(".//tr")
        ]
        if rows and "Suffix" in rows[0]:
            if any(len(row) != len(rows[0]) for row in rows[1:]):
                raise ResponseError("Unexpected exchange table width")
            return [dict(zip(rows[0], row)) for row in rows[1:]]
    raise ResponseError("Exchange table missing")


def utc_seconds(stamp: int) -> datetime:
    if type(stamp) is not int:
        raise ResponseError("Expected integer Unix seconds")
    try:
        return datetime.fromtimestamp(stamp, timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ResponseError("Invalid Unix timestamp") from exc


def share_rows(symbol: str, data: dict) -> list[dict]:
    meta = mapping(data.get("meta"), "shares metadata")
    if meta.get("symbol") != [symbol] or meta.get("type") != ["shares_out"]:
        raise ResponseError("Unexpected share series")
    times, values = data.get("timestamp", []), data.get("shares_out", [])
    if (
        not isinstance(times, list)
        or not isinstance(values, list)
        or len(times) != len(values)
    ):
        raise ResponseError("Share timestamps and counts disagree")
    rows = []
    for i, count in enumerate(values):
        if count is not None and (type(count) is not int or count < 0):
            raise ResponseError("Invalid share count")
        rows.append(
            {"observation": i, "timestamp": utc_seconds(times[i]), "shares_out": count}
        )
    return rows


def future_rows(symbol: str, chain: dict) -> list[dict]:
    contracts = chain.get("futures")
    details = mapping(chain.get("futuresChainDetails", {}), "contract details")
    if (
        not isinstance(contracts, list)
        or not all(isinstance(c, str) and c for c in contracts)
        or details.keys() - set(contracts)
    ):
        raise ResponseError("Unexpected futures chain")
    rows = []
    for contract in contracts:
        row = mapping(details.get(contract, {}), "contract")
        check_symbol(symbol, row, "headSymbolAsString")
        check_symbol(contract, row)
        if row.get("expireDate") is not None:
            expiry = utc_seconds(row["expireDate"])
            if (
                row.get("expireIsoDate")
                and expiry.isoformat().replace("+00:00", "Z") != row["expireIsoDate"]
            ):
                raise ResponseError("Inconsistent futures expiry")
        rows.append({**row, "symbol": symbol, "contractSymbol": contract})
    return rows


def isin_names(values: Names) -> list[str]:
    result = symbol_names(values)
    for value in result:
        if not re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]", value):
            raise ValueError("Expected a 12-character ISIN")
        digits = "".join(str(int(c, 36)) for c in value)
        doubled = (int(c) * (1 + i % 2) for i, c in enumerate(reversed(digits)))
        if sum(x // 10 + x % 10 for x in doubled) % 10:
            raise ValueError("Invalid ISIN check digit")
    return result
