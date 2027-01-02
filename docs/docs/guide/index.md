# Work with a portfolio

Create a client once and pass symbols to each method. By default, a client owns its session and reuses connections. Creating it makes no network requests. The context manager closes it after the last request.

```python
import yahooquery as yq

symbols = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOG"]
with yq.Client(workers=5) as client:
    bars = client.history(symbols, period="1mo")
    quotes = client.quotes(symbols)
    apple = client.price("AAPL")

print(bars.errors)
print(quotes.to_records(allow_partial=True))
print(apple.data.get("AAPL"))
```

## Choose symbols

Pass a string, comma- or space-separated names, or an iterable of strings. The client trims whitespace, uppercases symbols and removes duplicates in first-seen order. A single input still uses a symbol key. For example, `apple.data["AAPL"]` contains one price module.

Use `client.validate(symbols)` when you need to distinguish an invalid symbol from an empty result. A row with `valid=False` is a successful answer. Check [errors](../errors.md) for omitted symbols.

## Limit simultaneous requests

`quotes()` and `validate()` can send multiple symbols in a single request. Groups of up to 100 quotes or validations can run concurrently. History fetches each symbol separately. Use [incremental history](history.md#process-large-portfolios) to process a large portfolio in smaller groups. With five workers, all five history requests can start together. The default is four, so a fifth request waits for any worker to finish. Set `workers=1` to run sequentially. More concurrency can trigger Yahoo rate limits.

The synchronous client reuses worker threads across calls and blocks the caller until results are ready. For asyncio applications, [use `yq.AsyncClient`](async.md).

See [client configuration](configuration.md) for timeouts, retries, locales and session ownership.
