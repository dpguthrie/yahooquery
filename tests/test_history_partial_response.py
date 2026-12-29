import pandas as pd
import pytest

from yahooquery import Ticker


@pytest.fixture
def ticker():
    ticker = object.__new__(Ticker)
    ticker._symbols = ["AAPL", "MSFT"]
    return ticker


@pytest.mark.parametrize("period", ["4d", "1mo"])
def test_history_keeps_available_symbols(monkeypatch, ticker, period):
    timestamp = 1738593000
    chart = {
        "timestamp": [timestamp],
        "indicators": {"quote": [{"close": [410.0]}]},
    }
    responses = iter([{"MSFT": chart}] + ([{}] * 3 if period == "1mo" else []))
    monkeypatch.setattr(ticker, "_get_data", lambda *_: next(responses))

    result = ticker.history(period=period, interval="1m", adj_timezone=False)

    assert result.index.names == ["symbol", "date"]
    assert result.index.get_level_values("symbol").tolist() == ["MSFT"]
    assert result.index.get_level_values("date")[0] == pd.Timestamp(
        timestamp, unit="s", tz="UTC"
    )
    assert result["close"].tolist() == [410.0]


@pytest.mark.parametrize("period", ["4d", "1mo"])
def test_history_empty_when_all_symbols_are_omitted(monkeypatch, ticker, period):
    monkeypatch.setattr(ticker, "_get_data", lambda *_: {})

    result = ticker.history(period=period, interval="1m", adj_timezone=False)

    assert result.empty
    assert result.columns.tolist() == ["high", "low", "volume", "open", "close"]


def test_history_does_not_hide_batch_error(monkeypatch, ticker):
    monkeypatch.setattr(ticker, "_get_data", lambda *_: {"error": "HTTP 404 Not Found"})

    with pytest.raises(ValueError, match="HTTP 404 Not Found"):
        ticker.history(period="4d", interval="1m", adj_timezone=False)
