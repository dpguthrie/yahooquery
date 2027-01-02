# Performance and trade-offs

## Choose by workload

| Goal | Use | Cost or limitation |
| --- | --- | --- |
| Reduce elapsed time for large quote lists | `quotes()` or `validate()` with more than one worker | The same request count in a shorter burst can increase throttling. Pace request starts when needed. |
| Bound memory for a long export | [`iter_history()`](guide/history.md#process-large-portfolios) and release each batch | Waiting between batches increases total time. Results already processed cannot be rolled back automatically. |
| Reduce duplicate concurrent reads | [`MemoryCache(ttl=0)`](guide/configuration.md#reuse-requests) | Matching callers share the same upstream outcome. Snapshot isolation costs CPU and memory. |
| Reuse recent data | A short positive TTL | Values can be stale. Entry limits do not cap bytes. |
| Convert just a few fields | [`columns=`](guide/frames.md) | Reduces local conversion work. Download size is unchanged. |
| Write scalar data to Parquet | [`to_arrow()`](guide/frames.md#apache-arrow) | Requires PyArrow and materializes a table. Use a section or projection for nested objects. |
| Download fewer financial observations | [`metrics=`](guide/financials.md) | Excluded fields are unavailable for later analysis unless fetched again. |

## 3.13 measurements

These are medians of three fresh processes per case on macOS arm64, Python 3.12.13, eight async workers and a simulated 10 ms wait per data request. The history fixture has 252 bars per symbol. The offline replay isolates local scheduling and conversion. It cannot predict Yahoo latency or rate limits. RSS is peak memory for the process including imports and intermediate objects.

### Scheduling

| Operation | Symbols | Data requests | 3.12.1 ms | 3.13.0 ms |
| --- | ---: | ---: | ---: | ---: |
| Quotes | 10 | 1 | 11.2 | 11.2 |
| Quotes | 100 | 1 | 11.2 | 11.2 |
| Quotes | 1,000 | 10 | 111.6 | 22.7 |
| Validate | 1,000 | 10 | 111.0 | 22.6 |
| Balance sheet | 1 | 2 | 22.5 | 11.5 |
| Balance sheet | 8 | 16 | 22.6 | 22.6 |

Quote and validation groups contain up to 100 symbols. The scheduler keeps requests bounded and reconciles each group against its own symbols in input order. For a single financial statement symbol, independent batches of up to 500 metrics can overlap. For several symbols, the scheduler parallelizes across symbols and keeps batches for each symbol sequential. This avoids nested use of the same worker pool. A failed metric batch discards the symbol's partial statement. Some requests may already be running when another fails.

### Time to first usable history

These runs include fetching, conversion to Polars and checking the ordered symbols and closes. The batched consumer releases each frame. Both paths request every symbol once.

| Symbols | Method | First frame ms | Total ms | Peak MiB |
| ---: | --- | ---: | ---: | ---: |
| 100 | history | 176 | 177 | 95 |
| 100 | iter_history, 50 per batch | 92 | 183 | 86 |
| 500 | history | 820 | 826 | 170 |
| 500 | iter_history, 50 per batch | 92 | 919 | 87 |
| 1,000 | history | 1,624 | 1,636 | 264 |
| 1,000 | iter_history, 50 per batch | 92 | 1,855 | 87 |

The 1,000-symbol export used about 67% less peak memory and took about 13% longer overall. For comparison, 3.12.1 fetched and converted the full set in 1,652 ms at 265 MiB. No background prefetch means that a slow writer naturally limits requests. The client still holds the normalized symbol list and the current batch. For small portfolios or a single final DataFrame, use `history()`.

### Request reuse

Two reads of the same eight symbols and history options gave the following results.

| Calls | Cache policy | Requests | Total ms |
| --- | --- | ---: | ---: |
| Sequential | Off | 16 | 28.3 |
| Sequential | 60 seconds | 8 | 14.6 |
| Concurrent | Off | 16 | 28.4 |
| Concurrent | In-flight only | 8 | 14.6 |

The first sequential read took 14.1 ms uncached and 14.3 ms with reuse enabled. Copies keep callers from modifying one another's results. Copying every nested value in the eight-symbol sequential test took 27.2 ms for both reads. Copying validated scalar bar rows directly and recursively copying only metadata and actions reduced that total to 14.6 ms. If bar values ever include mutable objects, the copy strategy must change with them.

For 100 symbols, the first read increased from 148.9 to 151.6 ms with a 60-second TTL. The two reads together fell from 297.1 to 153.7 ms and from 200 requests to 100. This assumes enough cache space for every symbol. Reading a list larger than the cache in the same order twice can evict every entry before its next use.

### Table conversion

Each run converts 252,000 history rows after fetching. The timer excludes imports, first use of the engine and fetching. Selected columns are `symbol`, `date` and `close`, in that order. The full conversion preserves event columns, UTC timestamps and every price field.

| Engine | 3.12.1 full ms | 3.13.0 full ms | 3.13.0 selected ms |
| --- | ---: | ---: | ---: |
| pandas 3.1.2 | 241 | 231 | 53 |
| Polars 2.2.0 | 195 | 188 | 65 |
| PyArrow 27.0.0 | unavailable | 157 | 38 |

The largest improvement came from avoiding conversion of unused columns. Small differences between full conversions can vary across runs. All adapters read the same Python records, preserving the existing mutation and error behavior. Automatic conversion through Arrow would impose another dependency and limit the nested data allowed in the original adapters. Choose Arrow directly when the downstream tool accepts an Arrow table.

### Live checks and reproduction

A separate live check retrieved 101 US quotes in two data requests and 396 AAPL balance-sheet observations in two. Concurrent history calls for AAPL/MSFT and MSFT followed by a cached two-symbol iteration made two chart requests total. These are individual checks of request counts. In an earlier live sample, selecting two income metrics across 100 companies took 1.81 seconds compared with 7.17 seconds for the full income statement. The selected values matched, but the smaller request returned less data.

Run the offline matrix on macOS or Linux with the optional extras installed. The [contributor instructions](https://github.com/dpguthrie/yahooquery/blob/main/CONTRIBUTING.md#reproduce-the-313-benchmarks) also show how to compare tagged versions in the same environment.

```sh
uv run --all-extras python tools/benchmark_performance.py
uv run --all-extras python tools/benchmark_performance.py --sizes 1 8 --modes repeat cache overlap shared balance
uv run --all-extras python tools/benchmark_history.py
uv run --all-extras python tools/benchmark_mcp.py
```

The [Performance workflow](https://github.com/dpguthrie/yahooquery/actions/workflows/performance.yml) records these measurements weekly and on manual dispatch. The MCP replay compares inline pages and local files using response bytes, calls, peak allocations and elapsed time. A separate live step requests AAPL twice. Pull requests check request counts, result shapes and correctness. Shared runners vary enough that elapsed times are reported without fixed pass/fail thresholds.

## Original 3.0 history comparison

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

Combine overlapping symbol lists in one call when the ranges and options match. For example, `client.history(["AAPL", "MSFT", "msft", "GOOG"], period="5d")` sends three chart requests. Two separate calls for the pairs AAPL/MSFT and MSFT/GOOG send four. Each count assumes a successful first attempt. These counts assume the default `cache=None`. See [request reuse](guide/configuration.md#reuse-requests) for overlapping calls.

Use the completed result for `prices()`, `actions()`, `diagnostics()` and conversions. These operations make no requests. When you need fresh data, call the client again. To measure your own workload, count request events with [event hooks](guide/observability.md).
