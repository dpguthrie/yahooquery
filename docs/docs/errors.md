# Handle missing data and request failures

| What happened | What to check |
| --- | --- |
| Some symbols or screens failed | Inspect `result.errors` by key. Successful values remain in `result.data`. |
| A symbol returned an empty list | The request succeeded. Try a wider date range or check `validate()`. |
| Search or a public listing failed | Catch `yq.YahooError` around the call. These requests have no symbol key. |
| Authentication failed or the rate limit persisted | Catch `yq.SessionError` for the whole operation. Check consent or wait before trying again. |
| A response is malformed or identifies the wrong instrument | Inspect `yq.ResponseError`. For renamed tickers, check Yahoo's canonical symbol. |
| Arguments or extras are wrong | Fix a `ValueError` before retrying. For `ImportError`, install the [requested extra](guide/frames.md). |

## Check coverage

Check the result before converting to a table. A successful symbol with zero observations contributes no rows, so a table alone can hide gaps.

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.history(["AAPL", "MSFT"], period="1mo")

coverage = result.coverage
if coverage is not None:
    print(coverage.requested, coverage.with_data)
    print("No observations", coverage.empty)
    for key in coverage.failed:
        print(key, result.errors[key])
```

Both clients compute `result.coverage` locally on access. For keyed results, `yq.Coverage` contains immutable tuples in normalized input order. Repeated inputs count once.

| Attribute | Meaning |
| --- | --- |
| `requested` | All requested keys, such as symbols, saved screen IDs or ISINs |
| `with_data` | A record or series was returned. A record containing zero, null fields or `valid=False` still counts. |
| `empty` | A successful response contained no data for that key. A weekend can yield no daily bars. |
| `failed` | Keys in `result.errors`, including keys omitted from a batch |

The last three groups partition the requested keys. Unkeyed results such as search, custom screens and an aligned `history.prices()` table have `coverage=None`. Check the original history for symbol coverage. A client-wide error can still raise before a result exists.

Coverage describes what came back. It cannot establish whether every expected trading day or value is present. For statements, also inspect [missing and unsupported metrics](guide/financials.md). A symbol can have rows and missing metrics at the same time. Use `client.validate()` separately when you need an explicit validation response. An omission or HTTP 404 alone cannot establish delisting.

## Keep successful rows

```python
import yahooquery as yq

with yq.Client(workers=5, retries=1) as client:
    try:
        result = client.history(["AAPL", "MSFT"], period="1mo")
    except yq.SessionError as exc:
        print("Client-wide failure", exc.status)
    except yq.YahooError as exc:
        print("Request failed", exc.status)
    else:
        for symbol, error in result.errors.items():
            print(symbol, error.status, error.code)
        rows = result.to_records(allow_partial=True)
```

`yq.SessionError` and `yq.ResponseError` inherit from `yq.YahooError`. For HTTP failures, inspect `status` and Yahoo’s `code` when available.

## Retry behavior

Both clients default to two additional attempts for timeouts, HTTP 502, 503, 504 and 429. This includes read-only visualization POSTs. Set `retries=0` to turn transient retries off. The HTTP timeout applies to each attempt. One authentication refresh on a 401 or 403 has a separate budget.

The first retry waits a random 0.25–0.5 seconds. The delay range doubles with each attempt up to `max_retry_wait` seconds (default 30). A valid `Retry-After` in seconds or HTTP date takes precedence. If it exceeds `max_retry_wait`, the call fails without retrying early. After a 429 all workers on that client share one cooldown, including calls made concurrently. One request checks availability before the queue resumes. Independent clients have separate limits.

[Event hooks](guide/observability.md) report attempts, elapsed time, rate limits and terminal HTTP failures. Inspect `result.errors` separately for data errors.
