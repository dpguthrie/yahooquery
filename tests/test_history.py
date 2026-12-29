from datetime import UTC, date, datetime
from threading import Barrier, Event, current_thread

import pytest

from yahooquery import Client, ResponseError
from yahooquery.history import WEEK, chart_rows, windows

from .conftest import chart, envelope, reply


def test_explicit_dates(client, session):
    session.request.return_value = envelope("chart", [])
    r = client.history("A", end="2024-01-01")
    assert r.data == {"A": []}
    params = session.request.call_args.kwargs["params"]
    assert "range" not in params
    assert params["period2"] == 1704067200
    client.history("A", period="1mo", interval="1m", start=0, end=100, prepost=True)
    params = session.request.call_args.kwargs["params"]
    assert params["includePrePost"] == "true"
    assert (params["period1"], params["period2"]) == (0, 100)


def test_minute_windows():
    chunks = list(windows("1mo", "1m", None, None))
    assert len(chunks) == 4
    for i, chunk in enumerate(chunks):
        assert chunk["period2"] - chunk["period1"] == WEEK
        if i:
            assert chunk["period1"] == chunks[i - 1]["period2"]
    assert list(windows("1mo", "1m", 0, WEEK + 1))[-1] == {
        "period1": WEEK,
        "period2": WEEK + 1,
    }


def test_failed_window_not_partial(client, session):
    session.request.side_effect = [
        envelope("chart", [chart([1], close=[1])]),
        envelope("chart", [chart([2, 3], close=[2])]),
    ]
    r = client.history("X", start=0, end=WEEK + 10, interval="1m")
    assert isinstance(r.errors["X"], ResponseError)
    assert r.data == {}


def test_adjustment_and_events(client, session):
    data = chart([1, 2], open=[4, 6], close=[6, 8], volume=[1, None])
    data["indicators"]["adjclose"] = [{"adjclose": [3, 4]}]
    data["events"] = {
        "dividends": {"1": {"amount": 2}},
        "splits": {"2": {"numerator": 6, "denominator": 2}},
    }
    session.request.return_value = envelope("chart", [data])
    first, second = client.history("A", adjust=True).data["A"]
    assert (
        session.request.call_args.kwargs["params"]["events"] == "div,split,capitalGains"
    )
    assert first["dividends"] == 2
    assert "splits" not in first
    assert second["splits"] == 3
    assert second["volume"] is None
    assert (first["open"], second["close"]) == (2, 4)
    assert "adjclose" not in first
    assert client.dividends("A", start=0).data["A"] == [
        {"date": first["date"], "dividends": 2}
    ]
    assert session.request.call_args.kwargs["params"]["events"] == "div"


def test_daily_event_fallback_requires_a_unique_date():
    data = chart([1, 86401], close=[2, 3])
    data["events"] = {"dividends": {"2": {"amount": 1}, "86402": {"amount": 2}}}
    rows = chart_rows(data, interval="1d", adjust=False)
    assert [row["dividends"] for row in rows] == [1, 2]
    assert all(
        "dividends" not in row for row in chart_rows(data, interval="1h", adjust=False)
    )
    data["timestamp"] = [1, 3]
    with pytest.raises(ResponseError, match="Ambiguous daily bar"):
        chart_rows(data, interval="1d", adjust=False)


def test_events_shared_by_symbols_and_windows(client, session):
    data = chart([1], close=[2])
    data["events"] = {
        "capitalGains": {"1": {"amount": 0.5}},
        "dividends": {"1": {"amount": 1}},
        "splits": {"1": {"numerator": 3, "denominator": 1}},
    }
    session.request.return_value = envelope("chart", [data])
    events = iter(["capitalGains", "split", "splits"])
    result = client.history(
        ["A", "B"], events=events, start=0, end=WEEK + 1, interval="1m"
    )
    assert session.request.call_count == 4
    for call in session.request.call_args_list:
        assert call.kwargs["params"]["events"] == "split,capitalGains"
    for symbol in ("A", "B"):
        (row,) = result.data[symbol]
        assert row["capitalGains"] == 0.5 and row["splits"] == 3
        assert "dividends" not in row


@pytest.mark.parametrize("events", [None, []])
def test_prices_only(client, session, events):
    data = chart([1], close=[2])
    data["events"] = {"dividends": {"1": {"amount": 2}}}
    session.request.return_value = envelope("chart", [data])
    (row,) = client.history("A", events=events).to_records()
    assert "events" not in session.request.call_args.kwargs["params"]
    assert "dividends" not in row


@pytest.mark.parametrize("engine", ["pandas", "polars"])
@pytest.mark.parametrize("events,columns", [(None, set()), ("div", {"dividends"})])
def test_empty_event_columns(client, session, engine, events, columns):
    pytest.importorskip(engine)
    session.request.return_value = envelope("chart", [])
    result = client.history("A", events=events)
    frame = getattr(result, f"to_{engine}")()
    assert set(frame.columns) & {"dividends", "splits", "capitalGains"} == columns


@pytest.mark.parametrize("events", [False, "unknown", ["div", None]])
def test_invalid_events_before_io(client, session, events):
    with pytest.raises(ValueError, match="event"):
        client.history("A", events=events)
    session.request.assert_not_called()


def test_client_reuses_workers_and_joins_on_close(session):
    barrier = Barrier(2, timeout=3)
    threads = set()

    def respond(*args, **kwargs):
        threads.add(current_thread())
        barrier.wait()
        return envelope("chart", [])

    session.request.side_effect = respond
    with Client(session=session, workers=2) as client:
        for _ in range(2):
            assert client.history(["A", "B"]).data == {"A": [], "B": []}
        assert len(threads) == 2
    assert all(not thread.is_alive() for thread in threads)


def test_overlapping_dates_preserve_bars(client, session):
    # Two different source timestamps can share the same exchange-local day.
    data = chart([118800, 147600], close=[1, 2])
    data["meta"]["exchangeTimezoneName"] = "UTC"
    session.request.return_value = envelope("chart", [data])
    rows = client.history("A").data["A"]
    assert [r["date"] for r in rows] == [date(1970, 1, 2)] * 2
    assert [r["close"] for r in rows] == [1, 2]


@pytest.mark.parametrize(
    ("zone", "expected"),
    [
        ("America/New_York", 1),
        ("Asia/Hong_Kong", 1),
        ("Australia/Sydney", 2),
        ("America/Sao_Paulo", 1),
    ],
)
def test_zone_and_dst(zone, expected):
    data = chart([1667568600, 1667831400], close=[10, 11])
    data["meta"]["exchangeTimezoneName"] = zone
    result = chart_rows(data, interval="1d", adjust=False)
    assert result[0]["date"] == date(2022, 11, 3 + expected)
    assert result[1]["date"] == date(2022, 11, 6 + expected)
    assert result[0]["timestamp"] == datetime.fromtimestamp(1667568600, UTC)


def test_sao_and_live():
    data = chart([75600], close=[10])
    data["meta"]["exchangeName"] = "SAO"
    assert chart_rows(data, interval="1d", adjust=False)[0]["date"] == date(1970, 1, 1)
    data["meta"].pop("exchangeName")
    data["meta"]["regularMarketTime"] = 75600
    assert chart_rows(data, interval="1d", adjust=False)[0]["date"] == date(1970, 1, 1)


@pytest.mark.parametrize(
    "kwargs", [{"interval": "wrong"}, {"period": "bad"}, {"start": 10, "end": 5}]
)
def test_invalid_range(client, session, kwargs):
    with pytest.raises(ValueError):
        client.history("A", **kwargs)
    session.request.assert_not_called()


def test_bad_timestamp_is_local_to_symbol(client, session):
    session.request.side_effect = [
        envelope("chart", [chart([636977076120], close=[1])]),
        envelope("chart", [chart([1], close=[2])]),
    ]
    result = client.history(["BAD", "GOOD"])
    assert isinstance(result.errors["BAD"], ResponseError)
    assert result.data["GOOD"][0]["close"] == 2


@pytest.mark.parametrize("workers", [4, 5])
def test_five_symbols_start_when_capacity_allows(session, workers):
    first_wave = Barrier(workers, timeout=3)
    fifth_started = Event()

    def respond(method, url, **kwargs):
        symbol = url.rsplit("/", 1)[1]
        if symbol != "E" or workers == 5:
            first_wave.wait()
        if symbol == "E":
            fifth_started.set()
        elif symbol == "A":
            assert fifth_started.wait(timeout=3)
        elif symbol == "B":
            return reply({}, status=404)
        return envelope("chart", [chart([1], close=[ord(symbol)])])

    session.request.side_effect = respond
    with Client(session=session, workers=workers) as client:
        result = client.history(["A", "B", "C", "D", "E"])
    assert list(result.errors) == ["B"]
    assert list(result.data) == ["A", "C", "D", "E"]
    assert [r["close"] for r in result.to_records(allow_partial=True)] == [
        ord(symbol) for symbol in "ACDE"
    ]


def test_overnight_and_daily_futures_are_dated_by_source(client, session):
    # Sunday evening trading and the Monday daily bar have different local dates.
    times = [
        int(datetime.fromisoformat(stamp).timestamp())
        for stamp in ("2024-03-10T18:00:00-04:00", "2024-03-11T00:00:00-04:00")
    ]
    session.request.side_effect = [
        envelope("chart", [chart([t], close=[2])]) for t in times
    ]
    evening = client.history("ES=F", interval="1h").to_records()[0]
    daily = client.history("ES=F").to_records()[0]
    assert evening["date"] == date(2024, 3, 10)
    assert daily["date"] == date(2024, 3, 11)


@pytest.mark.parametrize("interval", ["1wk", "1mo"])
def test_aggregate_action_matches_bar_key(client, session, interval):
    data = chart([1675573200], close=[5])
    data["events"] = {"dividends": {"1675573200": {"date": 1676039400, "amount": 1}}}
    session.request.return_value = envelope("chart", [data])
    row = client.history("AAPL", interval=interval).to_records()[0]
    assert row["dividends"] == 1
    assert int(row["timestamp"].timestamp()) == 1675573200
