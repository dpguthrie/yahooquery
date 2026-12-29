# Retrieve historical prices

Request a date range with an inclusive start and exclusive end. This example retrieves daily bars for January 2025.

```python
from yahooquery import Client

with Client() as client:
    bars = client.history(["AAPL", "MSFT"], start="2025-01-01", end="2025-02-01")

print(bars.to_records()[:2])
```

## Choose a range and interval

The defaults are `period="ytd"` and `interval="1d"`. For the last five days of hourly bars, pass `period="5d", interval="1h"`. See the [history argument table](../api/history.md#arguments) for supported periods and intervals. Yahoo limits intraday lookback. A one-month minute request uses four seven-day windows.

Either date bound overrides the period. Use ISO strings, Python dates or datetimes, or integer Unix seconds. Naive dates use UTC. If you supply only one bound, the other defaults to 1942-01-01 or the current time.

Use `symbol` and `timestamp` as the bar key. See [dates and trading sessions](../dates.md) for exchange-local dates and overnight futures.

Use `prepost=True` for extended hours where available. Use `adjust=True` to adjust OHLC using Yahoo's adjusted close. Removing event columns does not change the price adjustment.

## Choose corporate actions

```python
from yahooquery import Client

with Client() as client:
    prices = client.history(["AAPL", "MSFT"], events=None)
    actions = client.history("AAPL", period="10y", events=["dividends", "splits"])
    payouts = client.dividends("AAPL", start="2024-01-01")
```

Omit `events` to request all three categories. Pass one name or an iterable of `dividends`, `splits` and `capitalGains`. Yahoo's aliases `div` and `split` also work. Use `None` or an empty list to omit events. Unknown names fail before a request. DataFrames include only the selected event columns and use nulls on bars without an event. Splits are ratios, so a four-for-one split is 4. The `dividends` shortcut returns only bars with a payout.

## Compare prices and inspect individual actions

```python
from yahooquery import Client

with Client() as client:
    history = client.history(["AAPL", "SAP.DE"], period="1y")
    dates = client.option_expirations("AAPL").to_records()
    if dates:
        contracts = client.options("AAPL", expiration=dates[0]["expiration"])
    futures = client.futures_chain("CL=F").to_records()

print(history.prices("close").to_records()[:2])
print(history.actions().to_records()[:2])
print(history.metadata["AAPL"][0].get("exchangeTimezoneName"))
```

Both projections run locally and retain per-symbol errors. Check `history.errors` before indexing metadata. Each symbol has one metadata dictionary per chart request, in order. A change of currency, time zone or instrument type across windows fails that symbol.

`prices()` uses exchange-local dates for daily and longer intervals. The same date can represent different closing instants. Intraday bars align by UTC timestamp. Each symbol keeps its own currency. Missing prices stay null. Duplicate cells raise `ValueError`. For adjusted history use `close`. A separate `adjclose` column is available only when Yahoo supplies it and adjustment is off.

`actions()` retains each selected event, including events without a matching bar. Use `timestamp` for the reported event time and `barTimestamp` for the key Yahoo uses to associate it with a bar. When two events of one kind map to a single bar, that bar’s scalar value is null. Use the individual events to avoid missing either payout. Yahoo can aggregate events before sending a weekly or monthly chart.
