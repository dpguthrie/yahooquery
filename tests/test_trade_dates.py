import asyncio
import sys
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock

import pytest

from yahooquery import AsyncClient, HistoryResult, YahooError

from .conftest import chart, envelope


def bars_at(*times):
    stamps = [
        int(datetime.fromisoformat(t).replace(tzinfo=timezone.utc).timestamp())
        for t in times
    ]
    return envelope("chart", [chart(stamps, close=[10] * len(stamps))])


def test_missing_dependency(client, session, monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas_market_calendars", None)
    session.request.return_value = bars_at("2024-03-11 13:30")
    bars = client.history("AAPL", interval="1h")
    with pytest.raises(ImportError, match=r"yahooquery\[calendars\]"):
        bars.with_trade_dates("NASDAQ")
    assert "tradeDate" not in bars.to_records()[0]


@pytest.fixture
def calendars():
    return pytest.importorskip("pandas_market_calendars")


def test_intraday_session_labels(client, session, calendars):
    # UTC bar starts around both DST changes, maintenance and holiday closures.
    cases = [
        ("2024-01-01 12:00", None),
        ("2024-03-03 23:00", "2024-03-04"),
        ("2024-03-10 21:59", None),
        ("2024-03-10 22:00", "2024-03-11"),
        ("2024-03-11 21:00", None),
        ("2024-11-03 23:00", "2024-11-04"),
        ("2026-11-25 23:00", "2026-11-27"),
        ("2026-11-26 18:00", None),
        ("2026-11-27 18:14", "2026-11-27"),
        ("2026-11-27 18:15", None),
        ("2026-11-29 22:59", None),
        ("2026-11-29 23:00", "2026-11-30"),
        ("2027-07-04 22:00", "2027-07-06"),
    ]
    session.request.return_value = bars_at(*(stamp for stamp, _ in cases))
    bars = client.history("es=f", interval="1h")
    assert isinstance(bars, HistoryResult)
    original = bars.to_records()
    client.close()
    rows = bars.with_trade_dates(
        "CME Globex Equity", trade_calendar="CME_TradeDate"
    ).to_records()
    assert [r.pop("tradeDate") for r in rows] == [
        date.fromisoformat(day) if day else None for _, day in cases
    ]
    assert rows == original == bars.to_records()
    assert bars.with_trade_dates("CME Globex Equity").to_records()[6][
        "tradeDate"
    ] == date(2026, 11, 26)
    session.request.assert_called_once()


@pytest.mark.parametrize("interval", ["1d", "5d", "1wk", "1mo", "3mo"])
def test_only_intraday(client, session, interval):
    session.request.return_value = envelope("chart", [])
    bars = client.history("ES=F", interval=interval)
    with pytest.raises(ValueError, match="intraday"):
        bars.with_trade_dates("CME Globex Equity")


def test_invalid_calendar(client, session, calendars):
    session.request.return_value = envelope("chart", [])
    bars = client.history("ES=F", interval="1h")
    with pytest.raises(ValueError, match="unknown-market"):
        bars.with_trade_dates("unknown-market")
    with pytest.raises(ValueError, match="unknown-dates"):
        bars.with_trade_dates("NYSE", trade_calendar="unknown-dates")


def test_breaks_and_partial_failures(client, session, calendars):
    session.request.side_effect = [
        bars_at("2026-11-25 03:59", "2026-11-25 04:00", "2026-11-25 05:00"),
        envelope("chart", [chart([1], close=[])]),
    ]
    result = client.history(
        ["0700.HK", "BAD"], interval="1m", period="1d"
    ).with_trade_dates("HKEX")
    with pytest.raises(YahooError, match="BAD"):
        result.to_records()
    day = date(2026, 11, 25)
    assert [r["tradeDate"] for r in result.to_records(allow_partial=True)] == [
        day,
        None,
        day,
    ]


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_trade_date_column(client, session, engine, calendars):
    module = pytest.importorskip(engine)
    session.request.side_effect = [
        bars_at("2026-11-27 17:59", "2026-11-27 18:00"),
        envelope("chart", []),
    ]
    for expected in ([date(2026, 11, 27), None], []):
        bars = client.history("SPY", interval="1m", period="1d")
        result = bars.with_trade_dates("NYSE")
        frame = getattr(result, "to_" + engine)()
        assert list(frame["tradeDate"]) == expected
        if engine == "polars":
            assert frame.schema["tradeDate"] == module.Date


def test_async_trade_dates(calendars):
    async def fetch():
        session = AsyncMock()
        session.request.return_value = bars_at("2026-11-29 23:00")
        async with AsyncClient(session=session) as client:
            return await client.history(["mnq=f", "MES=F"], interval="5m")

    rows = asyncio.run(fetch()).with_trade_dates("CME Globex Equity").to_records()
    assert [r["symbol"] for r in rows] == ["MNQ=F", "MES=F"]
    assert all(r["tradeDate"] == date(2026, 11, 30) for r in rows)


def test_calendar_interruptions(client, session, calendars, monkeypatch):
    from datetime import time

    market = calendars.get_calendar("NYSE")
    monkeypatch.setattr(
        type(market),
        "interruptions",
        [("2026-11-25", time(10), time(10, 15))],
    )
    session.request.return_value = bars_at(
        "2026-11-25 14:59", "2026-11-25 15:00", "2026-11-25 15:15"
    )
    bars = client.history("IBM", interval="1m", period="1d")
    rows = bars.with_trade_dates("NYSE").to_records()
    assert [r["tradeDate"] for r in rows] == [
        date(2026, 11, 25),
        None,
        date(2026, 11, 25),
    ]


def test_no_sessions_preserves_rows(client, session, calendars):
    session.request.return_value = bars_at("2026-12-26 16:00")
    bars = client.history("IBM", interval="1h")
    rows = bars.with_trade_dates("NYSE").to_records()
    assert rows == [dict(bars.to_records()[0], tradeDate=None)]
