from datetime import datetime

from yahooquery.base import _YahooFinance


def _base():
    # Bypass __init__ so no network session is created; _format_data only
    # needs an instance for its recursive calls.
    return _YahooFinance.__new__(_YahooFinance)


def test_format_data_out_of_range_timestamp_falls_back_to_raw():
    base = _base()
    data = {"startDate": 636977076120}
    result = base._format_data(data, ["startDate"])
    assert result["startDate"] == 636977076120


def test_format_data_valid_timestamp_is_formatted():
    base = _base()
    data = {"startDate": 1700000000}
    result = base._format_data(data, ["startDate"])
    expected = datetime.fromtimestamp(1700000000).strftime("%Y-%m-%d %H:%M:%S")
    assert result["startDate"] == expected
