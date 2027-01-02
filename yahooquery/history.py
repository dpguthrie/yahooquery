"""Chart window planning and conversion of parallel arrays to price bars."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil, isfinite
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ._trade_dates import trade_dates
from .constants import INTERVALS, PERIODS
from .data import Date, bounds, utc_seconds
from .result import Result
from .transport import ResponseError, mapping, single

DAY = 86400
WEEK = 7 * DAY


HistoryEvent = Literal["dividends", "splits", "capitalGains", "div", "split"]
Events = HistoryEvent | Iterable[HistoryEvent] | None
ALL_EVENTS: tuple[HistoryEvent, ...] = ("dividends", "splits", "capitalGains")
EVENT_CODES = {"dividends": "div", "splits": "split", "capitalGains": "capitalGains"}


def select_events(events: Events) -> tuple[str, ...]:
    """Resolve input once so generators work across all windows and symbols."""
    if events is None:
        return ()
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, Iterable):
        raise ValueError("Expected an event name, iterable of names or None")
    selected = set()
    for event in events:
        if not isinstance(event, str) or event not in ("div", "split", *ALL_EVENTS):
            raise ValueError(f"Unknown event {event!r}. Choose from {ALL_EVENTS}")
        selected.add(EVENT_CODES.get(event, event))
    return tuple(name for name, code in EVENT_CODES.items() if code in selected)


@dataclass
class Chart:
    bars: list[dict]
    metadata: list[dict]
    actions: list[dict]

    def __deepcopy__(self, memo):
        # Validated bars contain only immutable scalars. Metadata can be nested.
        return Chart(
            [row.copy() for row in self.bars],
            deepcopy(self.metadata, memo),
            deepcopy(self.actions, memo),
        )


class HistoryResult(Result[dict[str, list[dict]]]):
    """History bars with optional local trading-session labels."""

    def __init__(self, result: Result[dict[str, list[dict]]], interval: str):
        super().__init__(
            result.data, result.errors, "symbol", result._schema, _keys=result._keys
        )
        self.interval = interval
        self.metadata: dict[str, list[dict]] = {key: [] for key in self.data}
        self._actions: dict[str, list[dict]] = {key: [] for key in self.data}

    @classmethod
    def _from_charts(
        cls, result: Result[dict[str, Chart]], interval: str, schema: dict[str, type]
    ) -> HistoryResult:
        bars = Result(
            {key: chart.bars for key, chart in result.data.items()},
            result.errors,
            "symbol",
            schema,
            _keys=result._keys,
        )
        history = cls(bars, interval)
        for key, chart in result.data.items():
            history.metadata[key] = chart.metadata
            history._actions[key] = chart.actions
        return history

    def actions(self) -> Result[dict[str, list[dict]]]:
        """Return selected events at their source time, independent of bar alignment."""
        return Result(
            self._actions,
            self.errors.copy(),
            "symbol",
            {
                "event": str,
                "timestamp": datetime,
                "barTimestamp": datetime,
                "barDate": date,
            },
            _keys=self._keys,
        )

    def diagnostics(
        self, *, scale_threshold: float = 10.0
    ) -> Result[dict[str, list[dict]]]:
        """Flag suspect bars locally without changing or refetching prices."""
        if type(scale_threshold) not in (int, float) or not 1 < scale_threshold < float(
            "inf"
        ):
            raise ValueError("scale_threshold must be finite and greater than one")
        data: dict[str, list[dict]] = {}
        for symbol, bars in self.data.items():
            findings = data[symbol] = []
            previous = None
            for bar in bars:
                for issue in _price_issues(bar, previous, scale_threshold):
                    findings.append(dict(bar, issue=issue, previousClose=previous))
                previous = bar.get("close")
        schema = {**self._schema, "issue": str, "previousClose": float}
        return Result(data, self.errors.copy(), "symbol", schema, _keys=self._keys)

    def prices(
        self, field: Literal["open", "high", "low", "close", "adjclose"] = "close"
    ) -> Result[list[dict]]:
        """Align one price per symbol by daily date or intraday instant."""
        if (
            field not in ("open", "high", "low", "close", "adjclose")
            or field not in self._schema
        ):
            raise ValueError("Choose an available price field")
        key = "timestamp" if self.interval.endswith(("m", "h")) else "date"
        schema = {key: self._schema[key], **dict.fromkeys(self.data, float)}
        table: dict[date, dict] = {}
        for symbol, bars in self.data.items():
            for bar in bars:
                stamp = bar[key]
                row = table.setdefault(stamp, {key: stamp})
                if symbol in row:
                    raise ValueError(f"Duplicate {key} for {symbol}")
                row[symbol] = bar.get(field)
        blank = dict.fromkeys(schema)
        return Result(
            [{**blank, **table[t]} for t in sorted(table)],
            self.errors.copy(),
            _schema=schema,
        )

    def with_trade_dates(
        self, calendar: str, *, trade_calendar: str | None = None
    ) -> Result[dict[str, list[dict]]]:
        """Add tradeDate for intraday bars sharing a pandas_market_calendars schedule.

        Optionally roll session dates to the next valid day in trade_calendar.
        Rows outside scheduled hours have a null tradeDate.
        """
        if not self.interval.endswith(("m", "h")):
            raise ValueError("with_trade_dates() requires an intraday interval")
        stamps = {row["timestamp"] for bars in self.data.values() for row in bars}
        labels = trade_dates(stamps, calendar, trade_calendar)
        data = {
            symbol: [dict(row, tradeDate=labels[row["timestamp"]]) for row in bars]
            for symbol, bars in self.data.items()
        }
        return Result(
            data,
            self.errors.copy(),
            "symbol",
            {**self._schema, "tradeDate": date},
            _keys=self._keys,
        )


def _price_issues(bar: dict, previous: float | None, threshold: float) -> Iterator[str]:
    close = bar.get("close")
    if close is None:
        yield "missing_close"
    low, high = bar.get("low"), bar.get("high")
    if low is not None and high is not None and low > high:
        yield "inverted_range"
    for field in ("open", "close"):
        price = bar.get(field)
        if price is not None and (
            (low is not None and price < low) or (high is not None and price > high)
        ):
            yield f"{field}_outside_range"
    if previous is not None and close is not None and min(previous, close) > 0:
        if max(previous, close) / min(previous, close) >= threshold:
            yield "scale_change"


class ChartWindow(TypedDict, total=False):
    range: str
    period1: int
    period2: int


def windows(
    period: str, interval: str, start: Date | None, end: Date | None
) -> Iterator[ChartWindow]:
    if interval not in INTERVALS:
        raise ValueError(f"Unsupported interval: {interval}")
    # Yahoo can silently downsample range=max to monthly or quarterly bars.
    if start is not None or end is not None or period == "max":
        first, last = bounds(start, end)
    elif interval == "1m" and period in {"1mo", "30d"}:
        now = time.time()
        last = int(now)
        if period == "1mo":
            first = last - 4 * WEEK
        else:
            # A partial minute at the retention boundary can expire in transit.
            first = ceil((now - 30 * DAY) / 60) * 60
    else:
        if period not in PERIODS:
            raise ValueError(f"Unsupported period: {period}")
        yield {"range": period}
        return
    if interval != "1m":
        yield {"period1": first, "period2": last}
        return
    if last - first > 30 * DAY:
        raise ValueError("Minute history requires a window of at most 30 days")
    for left in range(first, last, WEEK):
        yield {"period1": left, "period2": min(last, left + WEEK)}


def recovery_window(
    window: ChartWindow, interval: str, chart: dict
) -> ChartWindow | None:
    """Yahoo can return no timestamps for a week or less of futures bars."""
    if (
        "period1" not in window
        or window["period2"] - window["period1"] > WEEK
        or not (interval == "1d" or interval.endswith(("m", "h")))
        or chart.get("meta", {}).get("instrumentType") != "FUTURE"
        or chart.get("timestamp")
        or chart.get("events")
    ):
        return None

    end = window["period2"]
    start = end - 8 * DAY
    # Avoid crossing the intraday retention boundary on older requests.
    if interval != "1d" and start < time.time() - 30 * DAY:
        start = window["period1"]
        end = start + 8 * DAY
    return {"period1": start, "period2": end}


def chart_limits(
    ranges: list[ChartWindow], interval: str, start: Date | None, end: Date | None
) -> tuple[date, date] | None:
    """Use the full request bounds even when Yahoo needs multiple windows."""
    if start is None and end is None:
        return None

    def limit(value: Date | None, seconds: int) -> date:
        if not interval.endswith(("m", "h")):
            if isinstance(value, date) and not isinstance(value, datetime):
                return value
            if isinstance(value, str):
                try:
                    return date.fromisoformat(value)
                except ValueError:
                    pass
        return utc_seconds(seconds)

    return limit(start, ranges[0]["period1"]), limit(end, ranges[-1]["period2"])


def _resolve_limit(value: date, zone: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, datetime.min.time(), zone)


BAR_SCHEMA = {
    "date": date,
    "timestamp": datetime,
    "exchangeTimezone": str,
    "open": float,
    "high": float,
    "low": float,
    "close": float,
    "volume": int,
    "adjclose": float,
    "dividends": float,
    "splits": float,
    "capitalGains": float,
}


def _adjust(row: dict) -> None:
    close = row.get("close")
    adjusted = row.pop("adjclose")
    if close is None and adjusted is None:
        return
    if not close or adjusted is None:
        raise ResponseError("Cannot adjust a bar with missing prices or zero close")
    for key in ("open", "high", "low"):
        if row.get(key) is not None:
            row[key] *= adjusted / close
    row["close"] = adjusted


def _local_day(timestamp: datetime, zone: ZoneInfo) -> date:
    # Yahoo already dates daily bars. A time of day alone cannot identify a session.
    try:
        return timestamp.astimezone(zone).date()
    except OverflowError as exc:
        raise ResponseError("Invalid local chart date") from exc


def _number(value: object, field: str) -> int | float:
    if type(value) is int or (isinstance(value, float) and isfinite(value)):
        return value
    raise ResponseError(f"Invalid numeric value for {field}")


def _columns(data: dict, count: int, adjust: bool) -> dict[str, list]:
    if not count and data.get("indicators") is None:
        return {}
    indicators = mapping(data.get("indicators"), "indicators")
    columns = {**single(indicators.get("quote")), **single(indicators.get("adjclose"))}
    if count and not columns:
        raise ResponseError("Missing chart prices")
    for field, values in columns.items():
        if not isinstance(values, list) or len(values) != count:
            raise ResponseError("Chart timestamps and price arrays disagree")
        for value in values:
            if value is not None:
                _number(value, field)
                if field == "volume" and type(value) is not int:
                    raise ResponseError("Invalid chart volume")
    if count and adjust and "adjclose" not in columns:
        raise ResponseError("Adjusted close unavailable for this interval")
    return columns


def _overlaps_start(
    stamp: datetime, start: datetime, interval: str, zone: ZoneInfo
) -> bool:
    # Yahoo can label a partial bar with the start of the entire period.
    if interval not in ("5d", "1wk", "1mo", "3mo"):
        return False
    first = _local_day(start, zone)
    label = _local_day(stamp, zone)
    if interval in ("5d", "1wk"):
        return first - label < timedelta(days=5 if interval == "5d" else 7)
    months = (first.year - label.year) * 12 + first.month - label.month
    return months < (1 if interval == "1mo" else 3)


def chart_rows(
    data: dict,
    *,
    interval: str,
    adjust: bool,
    events: tuple[str, ...] = ALL_EVENTS,
    actions: dict | None = None,
    limits: tuple[date, date] | None = None,
) -> list[dict]:
    meta = mapping(data.get("meta", {}), "chart metadata")
    actual = meta.get("dataGranularity")
    if (
        actual is not None
        and actual != interval
        and not (interval in ("1h", "60m") and actual in ("1h", "60m"))
    ):
        raise ResponseError(f"Requested {interval} bars, got {actual}")
    timestamps = data.get("timestamp")
    if timestamps is None:
        timestamps = []
    if not isinstance(timestamps, list):
        raise ResponseError("Expected a chart timestamp array")
    columns = _columns(data, len(timestamps), adjust)
    try:
        zone = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ResponseError("Unknown exchange time zone") from exc
    span = None
    if limits is not None:
        first, last = limits
        span = _resolve_limit(first, zone), _resolve_limit(last, zone)
    rows = []
    for i, stamp in enumerate(timestamps):
        timestamp = utc_seconds(stamp)
        if span:
            lower, upper = span
            if timestamp >= upper:
                continue
            if timestamp < lower and not _overlaps_start(
                timestamp, lower, interval, zone
            ):
                continue
        row = {key: values[i] for key, values in columns.items()}
        if adjust:
            _adjust(row)
        row["date"] = _local_day(timestamp, zone)
        row["timestamp"] = timestamp
        row["exchangeTimezone"] = zone.key
        rows.append(row)
    if events and data.get("events") is not None:
        source = mapping(data["events"], "events")
        selected = {key: source[key] for key in events if key in source}
        if selected:
            _add_events(rows, selected, zone, interval, actions, span)
    return rows


def _action(kind: str, event: dict) -> float | int | None:
    if kind != "splits":
        return _number(event.get("amount"), kind)
    denominator = _number(event.get("denominator"), "split denominator")
    numerator = _number(event.get("numerator"), "split numerator")
    return numerator / denominator if denominator else None


def _add_events(
    rows: list[dict],
    events: dict,
    zone: ZoneInfo,
    interval: str,
    actions: dict | None,
    span: tuple[datetime, datetime] | None,
) -> None:
    by_stamp = {row["timestamp"]: row for row in rows}
    by_day: dict[date, list[dict]] = defaultdict(list)
    for kind, entries in events.items():
        for key, raw in mapping(entries, kind).items():
            try:
                stamp = utc_seconds(int(key))
            except (ValueError, TypeError, OverflowError) as exc:
                raise ResponseError(f"Invalid timestamp for {kind}") from exc
            event = mapping(raw, kind)
            source = (
                utc_seconds(event["date"]) if event.get("date") is not None else None
            )
            if span and not span[0] <= (source or stamp) < span[1]:
                continue
            value = _action(kind, event)
            # For weekly/monthly bars the key is the bar time, not event["date"].
            row = by_stamp.get(stamp)
            if row is None and interval == "1d" and rows:
                # Only index local dates when an event misses the exact bar time.
                if not by_day:
                    for bar in rows:
                        by_day[bar["date"]].append(bar)
                matches = by_day.get(_local_day(stamp, zone), [])
                if len(matches) > 1:
                    raise ResponseError(f"Ambiguous daily bar for {kind}")
                row = matches[0] if matches else None
            if actions is not None:
                observation = dict(
                    event,
                    event=kind,
                    barTimestamp=stamp,
                    barDate=row["date"] if row is not None else None,
                    timestamp=source,
                )
                if actions.setdefault((kind, key), observation) != observation:
                    raise ResponseError(f"Conflicting {kind} event")
            if row is not None:
                if kind in row:
                    # A single scalar cannot represent multiple source events.
                    row[kind] = None
                    continue
                row[kind] = value


def merge_bars(bars: dict[datetime, dict], rows: list[dict]) -> None:
    """Adjacent minute requests may repeat the same boundary bar."""
    for row in rows:
        stamp = row["timestamp"]
        if bars.setdefault(stamp, row) != row:
            raise ResponseError(f"Conflicting chart bars for {stamp}")
