"""Match UTC bar starts to sessions supplied by pandas_market_calendars."""

from __future__ import annotations

from datetime import date, datetime, timedelta


def _calendar(name: str):
    try:
        from pandas_market_calendars import get_calendar
    except ImportError as exc:
        raise ImportError(
            "Install yahooquery[calendars] on Python 3.10+ to use with_trade_dates()"
        ) from exc
    try:
        return get_calendar(name)
    except RuntimeError as exc:
        raise ValueError(
            f"Unknown calendar {name!r}. "
            "See pandas_market_calendars.get_calendar_names()"
        ) from exc


def trade_dates(
    stamps: set[datetime], calendar: str, trade_calendar: str | None
) -> dict[datetime, date | None]:
    market = _calendar(calendar)
    trading = _calendar(trade_calendar) if trade_calendar is not None else None
    if not stamps:
        return {}

    import pandas as pd

    ordered = sorted(stamps)
    times = pd.DatetimeIndex(ordered)
    # Session labels can fall on a different local day from the UTC bar start.
    local = times.tz_convert(market.tz)
    hours = market.schedule(
        local[0].date() - timedelta(days=1),
        local[-1].date() + timedelta(days=1),
        interruptions=True,
    )
    if hours.empty:
        return dict.fromkeys(stamps)

    labels = hours.index
    if trading is not None:
        # A shortened holiday session can belong to the next eligible trade date.
        end = trading.holidays().rollforward(labels[-1])
        eligible = trading.valid_days(labels[0], end, tz=None)
        indices = eligible.get_indexer(labels, method="backfill")
        if (indices < 0).any():
            raise ValueError("Trade calendar does not cover the requested sessions")
        labels = eligible[indices]

    sessions = pd.IntervalIndex.from_arrays(
        hours.market_open, hours.market_close, closed="left"
    )
    matches = sessions.get_indexer(times)
    for start in hours:
        if start == "break_start" or start.startswith("interruption_start_"):
            end = start.replace("start", "end")
            pauses = hours[[start, end]].dropna()
            if not pauses.empty:
                breaks = pd.IntervalIndex.from_arrays(
                    pauses[start], pauses[end], closed="left"
                )
                matches[breaks.get_indexer(times) >= 0] = -1

    days = labels.date
    return {
        stamp: days[index] if index >= 0 else None
        for stamp, index in zip(ordered, matches)
    }
