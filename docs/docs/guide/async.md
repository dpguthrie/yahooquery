# Fetch data with asyncio

Use `yq.AsyncClient` when your program already runs an event loop. To fetch history for several symbols, pass them to one call. Use `asyncio.gather` to overlap independent calls, such as prices and income statements.

```python
import asyncio

import yahooquery as yq


async def main():
    symbols = ["AAPL", "MSFT", "AMZN", "GOOG", "JPM"]
    async with yq.AsyncClient() as client:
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

The default limit of four applies to simultaneous HTTP requests across the async client, including concurrent calls. A higher limit can increase exposure to Yahoo rate limits. Use [max_requests_per_second](configuration.md#pace-requests) to space out requests and [async hooks](observability.md#observe-async-requests) to track retries. History windows for a single symbol stay sequential. A single-symbol statement can request multiple metric batches concurrently. With multiple symbols, the client schedules work across symbols. Quote and validation groups can also run concurrently. Cancelling a multi-symbol call cancels and drains the workers belonging to it. Per-symbol failures still appear in `result.errors`.

For [incremental history](history.md#process-large-portfolios), use `async for batch in client.iter_history(symbols)`. For ordinary requests, await the fetch before converting. For example, `df = (await client.history(symbols)).to_polars()` works inside the context. All conversions run synchronously on local data. Large conversions can occupy the event loop.

## Reuse a client in FastAPI

Create one `yq.AsyncClient` for the [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/). Each request borrows the client from [lifespan state](https://www.starlette.io/lifespan/). On shutdown, leaving `async with` closes the client. Keep it open between requests.

This example uses Python 3.12. Install the dependencies in a virtual environment.

```sh
python -m pip install yahooquery fastapi uvicorn
```

Save this as `app.py`.

```python
from contextlib import asynccontextmanager
from typing import Annotated

import yahooquery as yq
from fastapi import FastAPI, HTTPException, Path, Request


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with yq.AsyncClient() as client:
        yield {"finance": client}


app = FastAPI(lifespan=lifespan)


@app.get("/history/{symbol}")
async def history(
    request: Request,
    symbol: Annotated[str, Path(pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=-]{0,31}$")],
):
    client: yq.AsyncClient = request.state.finance
    try:
        bars = await client.history(symbol, period="5d")
        return bars.to_records()
    except yq.YahooError as exc:
        raise HTTPException(status_code=502, detail="Price history unavailable") from exc
```

Run `python -m uvicorn app:app` and open `http://127.0.0.1:8000/history/AAPL`. The route accepts one ticker, including symbols such as `BRK-B` or `^GSPC`. FastAPI serializes the dates and timestamps in the returned records. An empty history returns `[]`. A request failure or a symbol error during conversion returns HTTP 502.

FastAPI runs the event loop. Call `await` directly in the route. Each Uvicorn worker process has its own client and concurrency limit. With two processes and the default of four simultaneous Yahoo requests per client, the application can send up to eight at once.

For [lifespan tests](https://fastapi.tiangolo.com/advanced/testing-events/), import `TestClient` from `fastapi.testclient`. Use `with TestClient(app) as api:` so startup and shutdown run during the test.
