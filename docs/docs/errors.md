# Handle missing data and request failures

| What happened | What to check |
| --- | --- |
| Some symbols or screens failed | Inspect `result.errors` by key. Successful values remain in `result.data`. |
| A symbol returned an empty list | The request succeeded. Try a wider date range or check `validate()`. |
| Search or a public listing failed | Catch `yq.YahooError` around the call. These requests have no symbol key. |
| Authentication failed or the rate limit persisted | Catch `yq.SessionError` for the whole operation. Check consent or wait before trying again. |
| A response is malformed or identifies the wrong instrument | Inspect `yq.ResponseError`. For renamed tickers, check Yahoo's canonical symbol. |
| Arguments or extras are wrong | Fix a `ValueError` before retrying. For `ImportError`, install the [requested extra](guide/frames.md). |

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
