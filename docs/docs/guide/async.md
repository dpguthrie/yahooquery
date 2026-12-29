# Fetch data with asyncio

Use `AsyncClient` when your program already runs an event loop. To fetch history for several symbols, pass them to one call. Use `asyncio.gather` to overlap independent calls, such as prices and income statements.

```python
import asyncio
from yahooquery import AsyncClient


async def main():
    symbols = ["AAPL", "MSFT", "AMZN", "GOOG", "JPM"]
    async with AsyncClient(workers=5) as client:
        bars = await client.history(symbols, period="1mo")
        prices, income = await asyncio.gather(
            client.price(symbols),
            client.income_statement(symbols, metrics=["TotalRevenue", "BasicEPS"]),
        )
    print(bars.to_records()[:2])
    print(prices.to_records()[:2])
    print(income.to_records(layout="wide")[:2])


asyncio.run(main())
```

## Run in a notebook

Keep the imports and function definition. Replace the final `asyncio.run(main())` with `await main()` when an event loop is already running. Keep each client on one event loop.

## Control concurrency

The default limit of four applies to simultaneous HTTP requests across the async client, including concurrent calls. A higher limit can increase exposure to Yahoo rate limits. History windows and financial chunks for a single symbol stay sequential. Cancelling a multi-symbol call cancels and drains the workers belonging to it. Per-symbol failures still appear in `result.errors`.

Await the fetch before converting. For example, `df = (await client.history(symbols)).to_polars()` works inside the context. All conversions run synchronously on local data. Large conversions can occupy the event loop.
