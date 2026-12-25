import datetime

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from yahooquery import Ticker


@pytest.mark.parametrize("num_pairs", [1, 3])
def test_daily_history_preserves_rows_mapped_to_same_date(monkeypatch, num_pairs):
    """A late timestamp and the following morning can map to the same date."""
    dates = pd.date_range("2026-03-03", periods=num_pairs, tz="Asia/Kolkata")
    timestamps = [
        stamp
        for day in dates
        for stamp in (day - pd.Timedelta(hours=8), day + pd.Timedelta(hours=9))
    ]
    closes = list(range(100, 100 + len(timestamps)))
    data = {
        "^BSESN": {
            "meta": {
                "regularMarketTime": None,
                "exchangeTimezoneName": "Asia/Kolkata",
            },
            "timestamp": [int(ts.timestamp()) for ts in timestamps],
            "indicators": {"quote": [{"close": closes}]},
        }
    }
    # Bypass session initialization and stub only the chart request.
    ticker = Ticker.__new__(Ticker)
    ticker.symbols = ["^BSESN"]
    monkeypatch.setattr(ticker, "_get_data", lambda key, params: data)

    result = ticker.history(period="max", interval="1d")
    expected_index = pd.MultiIndex.from_tuples(
        [
            ("^BSESN", datetime.date(2026, 3, day))
            for day in range(3, 3 + num_pairs)
            for _ in range(2)
        ],
        names=["symbol", "date"],
    )
    assert_frame_equal(result, pd.DataFrame({"close": closes}, index=expected_index))
