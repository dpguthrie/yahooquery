"""Replay reported inputs without assuming the ticker still fails on Yahoo today."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from yahooquery import ResponseError

from .conftest import chart, envelope, reply
from .test_parity import compare


def test_pr348_sensex_max_daily(client, session):
    """#348 / #341. Preserve every source timestamp, including same-day bars."""
    days = [datetime(2026, 3, n, tzinfo=ZoneInfo("Asia/Kolkata")) for n in (3, 4, 5)]
    times = [int((d + timedelta(hours=h)).timestamp()) for d in days for h in (-8, 9)]
    prices = list(range(100, 106))
    data = chart(times, close=prices)
    data["meta"] = {"exchangeTimezoneName": "Asia/Kolkata", "regularMarketTime": None}
    data["indicators"]["adjclose"] = [{"adjclose": prices}]
    session.request.return_value = envelope("chart", [data])
    rows = client.history("^BSESN", period="max", adjust=True).to_records()
    assert [r["close"] for r in rows] == prices
    assert [r["date"] for r in rows] == [
        datetime.fromtimestamp(t, ZoneInfo("Asia/Kolkata")).date() for t in times
    ]
    assert [int(r["timestamp"].timestamp()) for r in rows] == times
    # Yahoo silently downsampled range=max on the original symbol.
    params = session.request.call_args.kwargs["params"]
    assert "range" not in params and params["period1"] == -883612800


@pytest.mark.parametrize("simulate_windows", [False, True])
def test_issue375_max_history_before_unix_epoch(session, monkeypatch, simulate_windows):
    """Windows gmtime rejects valid negative Unix timestamps."""

    class WindowsDatetime(datetime):
        @classmethod
        def fromtimestamp(cls, stamp, tz=None):
            if stamp < 0:
                raise OSError(22, "Invalid argument")
            return super().fromtimestamp(stamp, tz)

    monkeypatch.setattr("yahooquery.data.time.time", lambda: 1700000000)
    if simulate_windows:
        monkeypatch.setattr("yahooquery.data.datetime", WindowsDatetime)
    symbols = ["^GSPC", "^N225", "^TNX", "XOM"]
    first = datetime(1965, 1, 5, 15, tzinfo=UTC)
    last = datetime(1970, 1, 5, 15, tzinfo=UTC)
    times = [int(t.timestamp()) for t in (first, last)]
    data = chart(times, open=[2, 4], high=[4, 8], low=[1, 2], close=[4, 8])
    data["indicators"]["adjclose"] = [{"adjclose": [2, 4]}]
    data["events"] = {"dividends": {str(times[0]): {"amount": 1, "date": times[0]}}}
    result = compare(
        session,
        "history",
        [symbols],
        {"period": "max", "interval": "1d", "prepost": False, "adjust": True},
        [envelope("chart", [data]) for _ in symbols],
    )
    for symbol in symbols:
        rows = result.data[symbol]
        assert [r["timestamp"] for r in rows] == [first, last]
        assert [r["date"] for r in rows] == [date(1965, 1, 5), date(1970, 1, 5)]
        assert [r["close"] for r in rows] == [2, 4]
        assert [r["open"] for r in rows] == [1, 2]
        assert rows[0]["dividends"] == 1
        assert result.actions().data[symbol][0]["timestamp"] == first


def test_pr348_wrong_granularity(client, session):
    data = chart([1], close=[1])
    data["meta"]["dataGranularity"] = "3mo"
    session.request.return_value = envelope("chart", [data])
    result = client.history("^BSESN", period="max", interval="1d")
    assert isinstance(result.errors["^BSESN"], ResponseError)


def test_pr102_one_failure_in_564(client, session):
    """#102 / #97. One failed request between valid charts must stay isolated."""
    symbols = [f"S{i}" for i in range(563)]
    symbols.insert(10, "KBSR")

    def respond(method, url, **kwargs):
        if url.endswith("KBSR"):
            return reply({"chart": {"error": {"code": "Not Found"}}}, status=404)
        price = int(url.rsplit("S", 1)[1])
        return envelope("chart", [chart([1], close=[price])])

    session.request.side_effect = respond
    result = client.history(symbols, period="30d")
    assert list(result.errors) == ["KBSR"]
    assert len(result.data) == 563
    assert all(rows[0]["close"] == int(key[1:]) for key, rows in result.data.items())


@pytest.mark.parametrize(
    ("ticker", "zone", "stamp", "expected"),
    [
        ("^BVSP", "America/Sao_Paulo", "2021-03-12T19:05:00-03:00", "2021-03-12"),
        ("^TA125.TA", "Asia/Jerusalem", "2001-09-24T10:00:00+02:00", "2001-09-24"),
        ("QAN.AX", "Australia/Sydney", "2022-11-09T23:00:00+00:00", "2022-11-10"),
        ("CAM.WA", "Europe/Warsaw", "2023-02-10T08:00:00+00:00", "2023-02-10"),
    ],
)
def test_pr129_141_165_sessions(client, session, ticker, zone, stamp, expected):
    """#127, #145 and #163. Evening close, ambiguous midnight and no last trade."""
    data = chart([int(datetime.fromisoformat(stamp).timestamp())], close=[0.71])
    data["meta"] = {
        "exchangeTimezoneName": zone,
        "regularMarketTime": None,
        "exchangeName": "SAO" if ticker == "^BVSP" else "OTHER",
    }
    session.request.return_value = envelope("chart", [data])
    assert client.history(ticker).to_records()[0]["date"] == date.fromisoformat(
        expected
    )


def test_pr129_intraday_spring_forward(client, session):
    """#128. New York opened an hour earlier in UTC after the DST transition."""
    opens = [
        datetime(2022, 3, 11, 14, 30, tzinfo=UTC),
        datetime(2022, 3, 14, 13, 30, tzinfo=UTC),
    ]
    data = chart([int(t.timestamp()) for t in opens], close=[2, 3])
    data["meta"]["dataGranularity"] = "60m"
    session.request.return_value = envelope("chart", [data])
    bars = client.history("GOOG", interval="1h").to_records()
    assert [row["timestamp"] for row in bars] == opens
    for row in bars:
        local = row["timestamp"].astimezone(ZoneInfo(row["exchangeTimezone"]))
        assert (local.hour, local.minute) == (9, 30)


def test_pr141_split_dates_and_zero_denominator(client, session):
    """#142 and #144. Preserve the AMZN split day and null invalid ratios."""
    stamp = int(datetime(2022, 6, 6, 13, 30, tzinfo=UTC).timestamp())
    data = chart([stamp], close=[1])
    split = {"numerator": 20, "denominator": 1}
    data["events"] = {"splits": {str(stamp): split}}
    session.request.return_value = envelope("chart", [data])
    row = client.history("AMZN").to_records()[0]
    assert (row["date"], row["splits"]) == (date(2022, 6, 6), 20)
    split["denominator"] = 0
    assert client.history("ALCBI.PA", interval="1wk").to_records()[0]["splits"] is None


def test_pr182_318_period_end_is_per_call(client, session, monkeypatch):
    """#56. A long-lived process must advance period2 unless explicitly bounded."""
    session.request.side_effect = [
        reply(text="abc"),
        *[envelope("timeseries", []) for _ in range(3)],
    ]
    for now in (1700000000, 1700000100):
        monkeypatch.setattr("yahooquery.data.time.time", lambda t=now: t)
        client.financials("AAPL", metrics="NetIncome", start="2010-01-01", premium=True)
        call = session.request.call_args
        assert "/premium/" in call.args[1]
        assert call.kwargs["params"]["period1"] == 1262304000
        assert call.kwargs["params"]["period2"] == now
    client.financials(
        "AAPL", statement="balance_sheet", end=1700000000, metrics="TotalAssets"
    )
    params = session.request.call_args.kwargs["params"]
    assert params["type"] == "EQYZU_12M"
    assert params["period2"] == 1700000000


def test_pr338_empty_option_leg(client, session):
    session.request.side_effect = [
        reply(text="abc"),
        envelope("optionChain", [{"options": [{}]}]),
    ]
    assert client.options("AAPL").data == {"AAPL": []}


def test_pr351_nested_earnings_seconds(client, session):
    epochs = [1700000023, 1700000077]
    payload = {
        "earnings": {"earningsDate": epochs},
        "exDividendDate": epochs[1],
        "dividendDate": {"raw": epochs[0], "fmt": "2023-11-14"},
    }
    session.request.side_effect = [
        reply(text="abc"),
        envelope("quoteSummary", [{"calendarEvents": payload}]),
    ]
    events = client.summary("AAPL", "calendarEvents").data["AAPL"]["calendarEvents"]
    dates = events["earnings"]["earningsDate"]
    assert [int(v.timestamp()) for v in dates] == epochs
    assert events["exDividendDate"] == dates[1]
    assert events["dividendDate"] == dates[0]


def test_pr334_valuation_periods(client, session):
    """#334/#335. Columns on the statistics page use different IDs for 3M and TTM."""
    session.request.return_value = envelope(
        "timeseries",
        [
            {
                "meta": {"type": ["EQMJM_TTM"]},
                "EQMJM_TTM": [
                    {
                        "asOfDate": "2025-01-01",
                        "periodType": "TTM",
                        "reportedValue": {"raw": 32.5},
                    }
                ],
            },
            {
                "meta": {"type": ["EQMJM_3M"]},
                "EQMJM_3M": [
                    {
                        "asOfDate": "2025-01-01",
                        "periodType": "3M",
                        "reportedValue": {"raw": 29.0},
                    }
                ],
            },
        ],
    )
    rows = client.financials(
        "AAPL", "valuation", metrics="PeRatio", trailing=True
    ).to_records()
    assert session.request.call_args.kwargs["params"]["type"] == "EQMJM_3M,EQMJM_TTM"
    assert [(v["metric"], v["reportedValue"]) for v in rows] == [
        ("trailingPeRatio", 32.5),
        ("quarterlyPeRatio", 29.0),
    ]


@pytest.mark.parametrize(("period", "interval"), [("7d", "1m"), ("60d", "5m")])
def test_pr13_22_intraday_ranges(client, session, period, interval):
    session.request.return_value = envelope("chart", [])
    client.history("A", period=period, interval=interval)
    assert session.request.call_args.kwargs["params"]["range"] == period


def test_pr124_minute_boundary(client, session):
    """#124. Merge repeated source timestamps without dropping other bars."""
    week = 7 * 86400
    session.request.side_effect = [
        envelope("chart", [chart([week - 60, week], close=[1, 2])]),
        envelope("chart", [chart([week, week + 60], close=[2, 3])]),
    ]
    bars = client.history("AAPL", interval="1m", start=0, end=week + 120).to_records()
    assert [row["close"] for row in bars] == [1, 2, 3]
