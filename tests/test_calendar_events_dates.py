from datetime import datetime

from yahooquery import Ticker


def test_calendar_events_keeps_seconds_for_raw_earnings_dates(monkeypatch):
    ticker = Ticker.__new__(Ticker)
    ticker.formatted = False
    ticker.symbols = "AAPL"
    epochs = [1700000023, 1700000077]
    payload = {
        "AAPL": {
            "earnings": {"earningsDate": epochs},
            "dividendDate": {"raw": epochs[0], "fmt": "2023-11-14"},
            "exDividendDate": epochs[1],
        }
    }
    monkeypatch.setattr(ticker, "_get_data", lambda **kwargs: payload)

    result = ticker.calendar_events["AAPL"]
    assert result["earnings"]["earningsDate"] == [
        datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S") for epoch in epochs
    ]
    assert result["exDividendDate"] == result["earnings"]["earningsDate"][1]
    assert result["dividendDate"] == "2023-11-14"
