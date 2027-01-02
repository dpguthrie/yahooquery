# Retrieve historical prices

Request a date range with an inclusive start and exclusive end. This example retrieves daily bars for January 2025.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["AAPL", "MSFT"], start="2025-01-01", end="2025-02-01")

print(bars.to_records()[:2])
```

## Choose a range and interval

The defaults are `period="ytd"` and `interval="1d"`. For the last five days of hourly bars, pass `period="5d", interval="1h"`. See the [history argument table](../api/history.md#arguments) for supported periods and intervals. Yahoo limits intraday lookback. A one-month minute request uses four seven-day windows. For `period="30d", interval="1m"`, the first request starts at the first minute boundary inside the rolling 30-day limit. Requests delayed past that boundary can still fail.

Supplying either bound overrides `period`. An omitted start defaults to 1942-01-01. An omitted end defaults to the time of the request.

- For daily and longer intervals, a Python `date` or ISO date like `"2025-02-01"` filters the returned bars by each exchange’s calendar date. A daily bar can start on the previous UTC day.
- For intraday intervals, a date means midnight UTC. For any interval, use a datetime, ISO timestamp or integer Unix seconds to specify an instant. Naive datetimes use UTC.
- Yahoo can label a partial five-day, weekly, monthly or quarterly bar before `start`. The client keeps that opening bar and excludes bars labeled at or after `end`. Use daily bars for comparisons across adjacent date ranges.

If no bars fall in the requested range, a successful request returns an empty list for the symbol. Chart metadata can still include the latest market price.

Use `symbol` and `timestamp` as the bar key. See [dates and trading sessions](../dates.md) for exchange-local dates and overnight futures.

Use `prepost=True` for extended hours where available. Use `adjust=True` to adjust OHLC using Yahoo's adjusted close. Removing event columns does not change the price adjustment.

## Choose corporate actions

```python
import yahooquery as yq

with yq.Client() as client:
    prices = client.history(["AAPL", "MSFT"], events=None)
    actions = client.history("AAPL", period="10y", events=["dividends", "splits"])
    payouts = client.dividends("AAPL", start="2024-01-01")
```

Omit `events` to request all three categories. Pass one name or an iterable of `dividends`, `splits` and `capitalGains`. Yahoo's aliases `div` and `split` also work. Use `None` or an empty list to omit events. Unknown names fail before a request. DataFrames include only the selected event columns and use nulls on bars without an event. Splits are ratios, so a four-for-one split is 4. The `dividends` shortcut returns only bars with a payout.

## Compare prices and inspect individual actions

```python
import yahooquery as yq

with yq.Client() as client:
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

`actions()` retains each selected event in the requested range, including events without a matching bar. The range applies to the reported event time, falling back to the bar key when the time is missing. Use `timestamp` for the reported event time and `barTimestamp` for the key Yahoo uses to associate it with a bar. When two events of one kind map to a single bar, that bar’s scalar value is null. Use the individual events to avoid missing either payout. Yahoo can aggregate events before sending a weekly or monthly chart.

## Short futures windows

Use explicit bounds when you need specific futures dates. For example, this request covers March 7 through March 12, inclusive.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history("ES=F", start="2024-03-07", end="2024-03-13")

print([row["date"] for row in bars.to_records()])
```

Yahoo sometimes returns a successful chart without timestamps for a futures window of seven days or less. When Yahoo identifies the instrument as a future and returns no timestamps or events, both clients retry that window once over eight days at the same daily or intraday interval. Only bars and actions inside the original bounds are returned. Each one-minute window is handled separately. Both responses appear in `bars.metadata[symbol]`. A weekend can still produce an empty list.

The retry applies to windows with start and end timestamps, including those the client plans for one-minute `1mo` and `30d` requests. It leaves multi-day intervals, populated charts and Yahoo's relative ranges alone. If `period="5d"` returns no futures data, pass explicit dates. Five calendar days and five trading sessions can cover different dates.

## Check price quality

Call `diagnostics()` on a completed history result. It runs locally, keeps the source bars unchanged and returns a `yq.Result` with one row per finding. The same method works after awaiting async history.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["AAPL", "MSFT"], period="1y")

checks = bars.diagnostics(scale_threshold=10)
print(checks.errors)
for row in checks.to_records(allow_partial=True):
    print(row["symbol"], row["timestamp"], row["issue"], row["close"])
```

Each row includes the original bar, `previousClose` and an `issue` code. Symbols with no findings map to empty lists. A bar can have several findings. Call `checks.to_pandas()` or `checks.to_polars()` with the corresponding extra installed.

| Code | Meaning |
| --- | --- |
| `missing_close` | A returned bar has no close. Zero is a value. |
| `inverted_range` | Low exceeds high. |
| `open_outside_range`, `close_outside_range` | The price falls below the available low or above the available high. |
| `scale_change` | The larger of two adjacent positive closes divided by the smaller is at least `scale_threshold` (default 10, finite and greater than 1). |

Yahoo can report zero volume on the first intraday bar of a request even when an overlapping request reports trades. If volume matters, compare the same timestamp in a window that starts earlier. The client preserves zero and missing values separately.

These checks describe returned bars only. They cannot identify absent trading sessions. A missing, zero or negative close interrupts scale comparisons. A large move may reflect a split, a unit change or real trading. Check `bars.actions()`, the currency and the exchange before deciding how to handle a flagged price. With `adjust=True`, checks use the adjusted prices you requested.

## Process large portfolios

Use `iter_history()` when you can process or persist one group of symbols at a time. Each batch is a normal `HistoryResult`. Start with the default of 50 symbols and reduce it for long or intraday histories. Set `batch_size=None` for one batch.

```python
import yahooquery as yq

symbols = ["AAPL", "MSFT", "GOOG", "NVDA", "AMZN"]
with yq.Client() as client:
    for batch in client.iter_history(symbols, batch_size=2, period="1y"):
        if batch.errors:
            print(batch.errors)
        for row in batch.to_records(allow_partial=True)[:2]:
            print(row["symbol"], row["date"], row["close"])
```

With `AsyncClient`, use `async for` directly. This example needs the Polars extra.

```python
import yahooquery as yq

async def export_history(symbols, save):
    async with yq.AsyncClient() as client:
        async for batch in client.iter_history(symbols, batch_size=50, period="1y"):
            frame = batch.to_polars(columns=["symbol", "date", "close"])
            await save(frame)
```

- Start iterating while the client is open. The first iteration validates and normalizes the entire symbol input once, including duplicate removal, and plans the date windows. Yahoo evaluates relative ranges when each request arrives. Use explicit dates for a fixed cutoff.
- Each batch finishes before it is yielded. Symbols keep first-seen order. `workers` limits concurrency within the batch. The next batch starts on demand. Stopping early avoids the remaining requests.
- Inspect `batch.errors` and `batch.coverage` per group. A later session failure can interrupt the export after earlier writes. For resumable jobs, keep a checkpoint and make writes idempotent using symbol and timestamp.
- Memory savings require releasing earlier batches. Saving every result in a list or enabling a large history cache retains data. A single symbol's history is still fetched in full. See [measurements](../benchmarks.md).
