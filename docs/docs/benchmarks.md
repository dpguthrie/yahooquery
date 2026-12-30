# History performance

We timed daily price history for 2025, including conversion to a pandas DataFrame. The five-symbol request covered AAPL, MSFT, NVDA, AMZN and GOOG. A single-symbol request used AAPL. Times are medians in milliseconds from three runs with real Yahoo requests.

| Symbols | Call | 2.4.1 threaded | 3.0 `yq.Client` | 3.0 `yq.AsyncClient` |
| --- | --- | ---: | ---: | ---: |
| 1 | First | 677.2 | 172.2 | 181.9 |
| 1 | Repeat | 20.5 | 22.3 | 23.2 |
| 5 | First | 786.2 | 212.2 | 214.3 |
| 5 | Repeat | 142.1 | 104.2 | 106.6 |

In this sample 3.0 saved the most time on the first request. The 2.x client prepares an anonymous session and crumb up front. The 3.0 chart request can run without that step. Reusing the client lets both 3.0 implementations reuse connections. For one symbol on a warm connection, 2.x was slightly faster. Choose async when the application has other work to do while it waits.

## What matched

The sorted symbol, date and close values matched across clients and calls for all 250 rows per symbol, including all 1,250 rows in the portfolio. This check covers those three fields only.

- 2.4.1 returned a pandas DataFrame indexed by symbol and date. The sample had dividends and no splits column.
- Both 3.0 clients returned a `yq.HistoryResult` with `data` and `errors`. After `to_pandas()`, symbol and date were columns alongside the UTC timestamp and exchange time zone. Both selected event columns were present, including the empty splits column.

## How to interpret the timings

Each trial launched a separate process. The first measurement includes client setup, network I/O, parsing and conversion. The repeat immediately requests the same data on the same client. Both exclude imports and interpreter startup. We rotated client order, used five workers, the same Chrome profile, UTC, Python 3.12.13, pandas 2.3.3 and curl-cffi 0.18.0. Each client requested dividends and splits. The legacy test supplied a threaded anonymous session. The 3.0 clients disabled transient retries.

Network conditions, caching and Yahoo throttling can dominate small samples. These measurements describe one environment. For repeatable local comparisons, `tools/benchmark_history.py` simulates 10 ms of latency per request. Its `parse` measurement isolates the conversion of decoded chart arrays into daily bars with a dividend. It excludes simulated latency, JSON decoding and DataFrame conversion. Each chart contains 252 bars. The script reports median elapsed time and peak process memory across three runs. To repeat the network comparison, follow [the contributor instructions](https://github.com/dpguthrie/yahooquery/blob/main/CONTRIBUTING.md#live-history-comparison).

## Avoid repeating requests

Combine overlapping symbol lists in one call when the ranges and options match. For example, `client.history(["AAPL", "MSFT", "msft", "GOOG"], period="5d")` sends three chart requests. Two separate calls for the pairs AAPL/MSFT and MSFT/GOOG send four. Each count assumes a successful first attempt. Calls remain independent, even when they overlap in time.

Use the completed result for `prices()`, `actions()`, `diagnostics()` and conversions. These operations make no requests. When you need fresh data, call the client again. To measure your own workload, count request events with [event hooks](guide/observability.md).
