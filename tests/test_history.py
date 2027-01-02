from datetime import UTC, date, datetime
from threading import Barrier, Event, current_thread

import pytest

from yahooquery import Client, ResponseError
from yahooquery.history import WEEK, chart_rows, windows

from .conftest import chart, envelope, reply
from .test_parity import compare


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


@pytest.mark.parametrize("seconds, first", [(0, 0), (0.5, 60), (59, 60), (60, 60)])
def test_minute_retention_starts_at_first_in_range_bar(monkeypatch, seconds, first):
    now = 30 * 86400 + seconds
    monkeypatch.setattr("yahooquery.history.time.time", lambda: now)
    chunks = list(windows("30d", "1m", None, None))
    assert chunks[0]["period1"] == first
    assert chunks[-1]["period2"] == int(now)
    assert list(windows("30d", "1m", 1, 61)) == [{"period1": 1, "period2": 61}]


def test_short_future_recovery_preserves_local_bounds_and_options(session):
    meta = {
        "instrumentType": "FUTURE",
        "symbol": "ESH27.CME",
        "exchangeTimezoneName": "America/New_York",
    }
    times = [0, 18000, WEEK, WEEK + 18000]
    wider = chart(times, close=[2, 4, 6, 8])
    wider["meta"] = meta
    wider["indicators"]["adjclose"] = [{"adjclose": [1, 2, 3, 4]}]
    wider["events"] = {"dividends": {str(t): {"amount": t} for t in times}}
    result = compare(
        session,
        "history",
        [["ESH27.CME", "A"]],
        dict(
            start="1970-01-01",
            end="1970-01-08",
            adjust=True,
            prepost=True,
            events="div",
        ),
        [
            envelope("chart", [item])
            for item in (
                {"meta": meta, "indicators": {"quote": [{}]}},
                wider,
                chart([]),
            )
        ],
    )
    first, retry, other = [
        call.kwargs["params"] for call in session.request.call_args_list
    ]
    assert first == other
    assert retry == {**first, "period1": -86400}
    assert [r["close"] for r in result.data["ESH27.CME"]] == [2, 3]
    assert [r["amount"] for r in result.actions().data["ESH27.CME"]] == [18000, WEEK]
    assert result.metadata["ESH27.CME"] == [meta, meta]
    assert result.data["A"] == []


def test_recovered_minutes_do_not_overlap(session, monkeypatch):
    monkeypatch.setattr("yahooquery.history.time.time", lambda: WEEK * 2)
    empty = {"meta": {"instrumentType": "FUTURE"}, "timestamp": []}
    first = chart([0, WEEK], close=[1, 2])
    second = chart([0, WEEK, WEEK + 60], close=[9, 3, 4])
    result = compare(
        session,
        "history",
        ["X"],
        dict(start=0, end=WEEK + 60, interval="1m"),
        [envelope("chart", [item]) for item in (empty, first, empty, second)],
    )
    assert [r["close"] for r in result.data["X"]] == [1, 3]
    assert len(result.metadata["X"]) == 4


def test_old_intraday_recovery_respects_retention_and_exclusive_end(client, session):
    session.request.side_effect = [
        envelope("chart", [{"meta": {"instrumentType": "FUTURE"}}]),
        envelope("chart", [chart([0, 3600], close=[1, 2])]),
    ]
    result = client.history("X", start=0, end=3600, interval="1h")
    assert [r["close"] for r in result.data["X"]] == [1]
    params = session.request.call_args.kwargs["params"]
    assert (params["period1"], params["period2"]) == (0, 8 * 86400)


@pytest.mark.parametrize(
    "options, calls",
    [
        (dict(start=0, end=WEEK), 2),
        (dict(start=0, end=WEEK + 1), 1),
        (dict(start=0, end=10, interval="1wk"), 1),
        (dict(period="5d"), 1),
    ],
)
def test_empty_future_retry_is_bounded(client, session, options, calls):
    session.request.return_value = envelope(
        "chart", [{"meta": {"instrumentType": "FUTURE"}}]
    )
    assert client.history("X", **options).data == {"X": []}
    assert session.request.call_count == calls


@pytest.mark.parametrize(
    "data", [chart([10], close=[1]), chart([], close=[1]), {"timestamp": "bad"}]
)
def test_future_with_source_data_is_never_retried(client, session, data):
    data["meta"] = {"instrumentType": "FUTURE"}
    session.request.return_value = envelope("chart", [data])
    result = client.history("X", start=0, end=10)
    assert session.request.call_count == 1
    if data["timestamp"] == [10]:
        assert result.data == {"X": []}
    else:
        assert isinstance(result.errors["X"], ResponseError)


@pytest.mark.parametrize(
    "failure",
    [
        reply({}, status=404),
        envelope("chart", [{"meta": {"instrumentType": "EQUITY"}}]),
        envelope("chart", [{"meta": {"dataGranularity": "1mo"}}]),
        envelope("chart", [{"meta": {"symbol": "OTHER"}}]),
    ],
)
def test_failed_future_recovery_is_local(client, session, failure):
    session.request.side_effect = [
        envelope("chart", [{"meta": {"instrumentType": "FUTURE"}}]),
        failure,
        envelope("chart", [chart([1], close=[3])]),
    ]
    result = client.history("X A", start=0, end=10)
    assert list(result.errors) == ["X"]
    assert list(result.data) == ["A"]
    assert result.data["A"][0]["close"] == 3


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


@pytest.mark.parametrize(("day", "expected"), [(1, [1]), (2, [2]), (3, [])])
def test_adjacent_days_and_empty_range(session, day, expected):
    data = chart([0, 86400, 259200], close=[1, 2, 4])
    data["meta"]["exchangeTimezoneName"] = "UTC"
    data["events"] = {"dividends": {"0": {"amount": 1}, "86400": {"amount": 2}}}
    options = dict(start=date(1970, 1, day), end=f"1970-01-0{day + 1}")
    result = compare(session, "history", ["A"], options, [envelope("chart", [data])])
    assert [r["close"] for r in result.to_records()] == expected
    assert [r["A"] for r in result.prices().data] == expected
    assert [r["amount"] for r in result.actions().data["A"]] == expected
    assert result.metadata["A"] == [data["meta"]]
    session.reset_mock()
    payouts = compare(session, "dividends", ["A"], options, [envelope("chart", [data])])
    assert [r["dividends"] for r in payouts.data["A"]] == expected


def test_daily_dates_and_explicit_instants(client, session):
    # Local midnights in London move one hour earlier in UTC after the DST change.
    stamps = ["2025-03-30T00:00Z", "2025-03-30T23:00Z", "2025-03-31T23:00Z"]
    times = [int(datetime.fromisoformat(t).timestamp()) for t in stamps]
    data = chart(times, close=[1, 2, 3])
    data["meta"]["exchangeTimezoneName"] = "Europe/London"
    session.request.return_value = envelope("chart", [data])
    days = client.history("A", start="2025-03-30", end=date(2025, 3, 31))
    assert [r["close"] for r in days.data["A"]] == [1]
    instants = client.history("A", start=times[0], end="2025-03-31T01:00:00+01:00")
    assert [r["close"] for r in instants.data["A"]] == [1, 2]
    assert session.request.call_count == 2


def test_intraday_snapshot_and_zero_volume(session):
    data = chart([0, 60, 120, 86400], close=[1, 2, 3, 4], volume=[1, 0, 1, 0])
    result = compare(
        session,
        "history",
        ["A"],
        dict(start=60, end=120, interval="1h"),
        [envelope("chart", [data])],
    )
    assert [r["close"] for r in result.data["A"]] == [2]


def test_minute_bounds_apply_across_windows(session):
    first = chart([WEEK, WEEK + 120], close=[1, 2])
    last = chart([WEEK + 60, WEEK + 120], close=[3, 4])
    result = compare(
        session,
        "history",
        ["A"],
        dict(start=0, end=WEEK + 120, interval="1m"),
        [envelope("chart", [c]) for c in (first, last)],
    )
    assert [r["close"] for r in result.data["A"]] == [1, 3]


def test_partial_week_filters_actions_by_event_time(client, session):
    data = chart([-WEEK, 0, WEEK], close=[0, 1, 2])
    data["events"] = {
        "dividends": {"0": {"date": 100, "amount": 1}},
        "splits": {"0": {"date": 200, "numerator": 2, "denominator": 1}},
    }
    session.request.return_value = envelope("chart", [data])
    result = client.history("A", start=100, end=200, interval="1wk")
    (bar,) = result.data["A"]
    assert bar["dividends"] == 1 and "splits" not in bar
    assert [r["event"] for r in result.actions().data["A"]] == ["dividends"]


@pytest.mark.parametrize("interval", ["1mo", "3mo"])
def test_partial_month_across_new_year(client, session, interval):
    labels = ["2024-09-01", "2024-12-01", "2025-03-01"]
    times = [int(datetime.fromisoformat(t + "T00:00Z").timestamp()) for t in labels]
    data = chart(times, close=[1, 2, 3])
    data["meta"]["exchangeTimezoneName"] = "UTC"
    session.request.return_value = envelope("chart", [data])
    result = client.history(
        "A", start="2025-01-01", end="2025-03-01", interval=interval
    )
    assert [r["close"] for r in result.data["A"]] == ([2] if interval == "3mo" else [])


def test_diagnostics_keep_bars_and_failures(client, session):
    data = chart(
        [1, 2, 3, 4, 5, 6, 7],
        close=[None, 0, 100, 10, 100, -10, 1],
        open=[3, None, None, None, None, None, None],
        high=[2, 1, 99, 10, 100, None, None],
        low=[1, 2, 3, None, 100, None, None],
    )
    session.request.side_effect = [
        envelope("chart", [data]),
        reply({}, status=404),
        envelope("chart", []),
    ]
    bars = client.history("A B C")
    before = bars.to_records(allow_partial=True)
    result = bars.diagnostics()
    assert result.errors == bars.errors and list(result.errors) == ["B"]
    assert result.data["C"] == []
    assert [r["issue"] for r in result.data["A"]] == [
        "missing_close",
        "open_outside_range",
        "inverted_range",
        "close_outside_range",
        "close_outside_range",
        "scale_change",
        "scale_change",
    ]
    assert result.data["A"][-1]["previousClose"] == 10
    result.data["A"][0]["close"] = 10
    assert bars.to_records(allow_partial=True) == before
    assert session.request.call_count == 3


@pytest.mark.parametrize("threshold", [1, 0, -1, True, float("nan"), float("inf"), "2"])
def test_diagnostic_threshold(client, session, threshold):
    session.request.return_value = envelope("chart", [])
    with pytest.raises(ValueError, match="scale_threshold"):
        client.history("A").diagnostics(scale_threshold=threshold)


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_diagnostic_tables(engine, session):
    pytest.importorskip(engine)
    data = chart([1, 2], close=[2, 4])
    bars = compare(session, "history", ["A"], {}, [envelope("chart", [data])])
    empty = getattr(bars.diagnostics(), "to_" + engine)()
    table = getattr(bars.diagnostics(scale_threshold=2), "to_" + engine)()
    assert not len(empty) and list(empty.columns) == list(table.columns)
    assert list(table["issue"]) == ["scale_change"]
    assert list(table["previousClose"]) == [2]
