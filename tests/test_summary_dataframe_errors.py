"""Offline regression tests for quote-summary DataFrame conversion."""

import pandas as pd
import pytest

from yahooquery import Ticker


@pytest.fixture
def ticker(monkeypatch):
    ticker = Ticker.__new__(Ticker)
    ticker.formatted = False
    ticker.symbols = ["AAPL"]
    monkeypatch.setattr(
        Ticker,
        "_quote_summary",
        lambda self, modules: {"AAPL": {"history": [{"epsActual": 2.0}]}},
    )
    return ticker


def test_earnings_history_preserves_unexpected_concat_error(ticker, monkeypatch):
    def fail_concat(*args, **kwargs):
        raise RuntimeError("concat failed unexpectedly")

    monkeypatch.setattr(pd, "concat", fail_concat)
    with pytest.raises(RuntimeError, match="concat failed unexpectedly"):
        _ = ticker.earning_history


def test_earnings_history_returns_empty_frame_for_unavailable_data(ticker, monkeypatch):
    monkeypatch.setattr(
        Ticker,
        "_quote_summary",
        lambda self, modules: {"AAPL": "No fundamentals data found"},
    )
    assert ticker.earning_history.empty


def test_earnings_history_returns_rows(ticker):
    history = ticker.earning_history
    assert history.loc[("AAPL", 0), "epsActual"] == 2.0
