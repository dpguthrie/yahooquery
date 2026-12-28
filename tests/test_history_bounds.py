import pytest

from yahooquery import Ticker


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {"end": "2025-02-01"},
            {"period1": -883612800, "period2": 1738368000, "interval": "1d"},
        ),
        (
            {
                "period": "1mo",
                "interval": "1m",
                "start": "2025-01-30",
                "end": "2025-02-01",
            },
            {"period1": 1738195200, "period2": 1738368000, "interval": "1m"},
        ),
        ({"period": "5d"}, {"range": "5d", "interval": "1d"}),
    ],
)
def test_history_uses_explicit_bounds(monkeypatch, kwargs, expected):
    ticker = object.__new__(Ticker)
    ticker._symbols = ["aapl"]
    requests = []

    def chart(endpoint, params):
        assert endpoint == "chart"
        requests.append(params.copy())
        return {"aapl": {}}

    monkeypatch.setattr(ticker, "_get_data", chart)
    assert ticker.history(**kwargs).empty
    assert requests == [expected]


def test_unbounded_one_month_minute_history_still_uses_weekly_chunks(monkeypatch):
    ticker = object.__new__(Ticker)
    sentinel = object()
    monkeypatch.setattr(ticker, "_history_1m", lambda *_: sentinel)
    assert ticker.history(period="1mo", interval="1m") is sentinel
