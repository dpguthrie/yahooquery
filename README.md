# yahooquery 3.8.0

Version 3 changes the public API. See the [migration guide](https://dpguthrie.github.io/yahooquery/3.8/guide/migration/) before upgrading from 2.x.

Retrieve quotes, price history, financial statements, options, screeners and research through Yahoo Finance's unofficial endpoints. Use the same methods for one symbol or a portfolio.

Version 3.4 adds [offline catalogs](https://dpguthrie.github.io/yahooquery/3.8/guide/discovery/#explore-names-offline). Try `yq.financial_metrics(query="total revenue")` in Python or `search_financial_metrics` in an MCP host. Both return names you can use in financial statements.

Version 3.8 adds [MCP server extensions, opt-in intent and tool observations](https://dpguthrie.github.io/yahooquery/3.8/guide/mcp-observability/) for application owners.

Version 3.3 added a [local MCP server](https://dpguthrie.github.io/yahooquery/3.8/guide/mcp/) for instrument lookup, quotes, daily history, financials and screening. The base install stays independent of MCP.

Version 3.2 added [client settings and request pacing](https://dpguthrie.github.io/yahooquery/3.8/guide/configuration/) and [HTTP event hooks](https://dpguthrie.github.io/yahooquery/3.8/guide/observability/) to both clients. Python 3.9 and 3.10 users can install `yahooquery==3.1.0` and use the [3.1 guide](https://dpguthrie.github.io/yahooquery/3.1/).

Version 3.1 added [custom screens, economic releases and analyst ratings](https://dpguthrie.github.io/yahooquery/3.8/guide/discovery/). Use [`history.prices()` and `history.actions()`](https://dpguthrie.github.io/yahooquery/3.8/guide/history/#compare-prices-and-inspect-individual-actions) to compare prices or inspect payouts without another request.

## Installation

Choose the base package or add the DataFrame libraries you use.

```sh
python -m pip install yahooquery
python -m pip install 'yahooquery[pandas]'
python -m pip install 'yahooquery[polars]'
python -m pip install 'yahooquery[pandas,polars]'
```

Python 3.11 or newer is required. The base package returns Python data without a DataFrame dependency.

## Quick start

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.history(["AAPL", "MSFT"], period="1mo")

if result.errors:
    print(result.errors)
else:
    print(result.data["AAPL"][:2])
```

With the corresponding extras installed, convert the same result locally even after the session closes.

```python
prices = result.to_pandas()
bars = result.to_polars()
```

With the Polars extra installed, you can also chain calls directly.

```python
import yahooquery as yq

with yq.Client() as client:
    df = client.history(["AAPL", "MSFT"]).to_polars()
    prices = client.price(["AAPL", "MSFT"]).to_polars()
    income = client.income_statement(["AAPL", "MSFT"], metrics=["TotalRevenue", "BasicEPS"])
    wide = income.to_polars(layout="wide")
```

History includes dividends, splits and capital gains by default. Use `events=None` for prices only or `events=["dividends", "splits"]` to select specific events.

Conversion raises if any symbol failed. Inspect `result.errors` and pass `allow_partial=True` to use only successful results. A table has ordinary symbol and date columns.

Both clients retry temporary failures up to twice and coordinate rate-limit waits. Set `retries=0` to disable transient retries. See [failures and retries](https://dpguthrie.github.io/yahooquery/3.8/errors/#retry-behavior) for details.

## Configure a client

```python
import yahooquery as yq


def observe(event: yq.Event):
    print(event.endpoint, event.status_code, event.elapsed)


with yq.Client(max_requests_per_second=2, event_hooks={"response": [observe]}) as client:
    result = client.history(["AAPL", "MSFT", "AMZN"])
```

Explicit arguments take precedence over `YAHOOQUERY_*` settings such as `YAHOOQUERY_TIMEOUT` and `YAHOOQUERY_WORKERS`. Use `trust_env=False` to ignore these settings and environment proxies for a client-owned session. Async clients take async callbacks.

## Intraday trade dates

Install `python -m pip install 'yahooquery[calendars]'` to use [pandas_market_calendars](https://pandas-market-calendars.readthedocs.io/en/latest/). The extra brings in pandas. Select a calendar for a group of symbols that share trading hours.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["ES=F", "NQ=F"], period="5d", interval="1h")

labeled = bars.with_trade_dates("CME Globex Equity", trade_calendar="CME_TradeDate")
df = labeled.to_pandas()
```

The new result keeps `timestamp` and `date` and adds `tradeDate`. See [calendar selection and holiday sessions](https://dpguthrie.github.io/yahooquery/3.8/dates/#intraday-trade-dates).

## Async applications

Use `yq.AsyncClient` in an asyncio application. Each data method returns the same `yq.Result` after you await it. One call can fetch multiple symbols concurrently.

```python
import asyncio

import yahooquery as yq


async def main():
    symbols = ["AAPL", "MSFT", "AMZN", "GOOG", "JPM"]
    async with yq.AsyncClient(workers=5) as client:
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

In a notebook with a running event loop, use `await main()` in place of `asyncio.run(main())`. DataFrame conversion stays local and synchronous, for example `df = (await client.history(symbols)).to_polars()` inside the context.

## Local MCP server

With [uv](https://docs.astral.sh/uv/) installed, configure your MCP host to run this command over stdio.

```sh
uvx --from 'yahooquery[mcp]==3.8.0' yahooquery-mcp
```

Alternatively, install `python -m pip install 'yahooquery[mcp]'` and launch `python -m yahooquery.mcp`. The server waits for a host on stdin. Lookups and data requests send inputs to Yahoo Finance. See the [host configuration and tool reference](https://dpguthrie.github.io/yahooquery/3.8/guide/mcp/).

## Documentation

- [Stream price updates](https://dpguthrie.github.io/yahooquery/3.8/guide/streaming/) with `uv add "yahooquery[stream]"`.
- [Working with a portfolio](https://dpguthrie.github.io/yahooquery/3.8/guide/)
- [Migration from Ticker, Screener and Research](https://dpguthrie.github.io/yahooquery/3.8/guide/migration/)
- [Performance comparison with 2.4.1](https://dpguthrie.github.io/yahooquery/3.8/benchmarks/)
- [GitHub Pages documentation](https://dpguthrie.github.io/yahooquery/)
- [Read the Markdown guides on GitHub](https://github.com/dpguthrie/yahooquery/tree/main/docs/docs)

The versioned site keeps earlier releases available alongside the latest guide. Each version has a Markdown index at `llms.txt` and a combined guide at `llms-full.txt`. The API reference is generated from the package.

Yahoo can change these endpoints or restrict content. Subscriber calls require an authorized session. Review the [MIT license](https://github.com/dpguthrie/yahooquery/blob/main/LICENSE.txt) for this package.

## Development

```sh
uv sync --all-extras
uv run --no-sync pytest -W error
uv run --no-sync ruff check
uv run --no-sync python docs/build.py
```

The default tests use offline fixtures. Run `YAHOOQUERY_LIVE=1 uv run --no-sync pytest tests/test_live.py` to make public Yahoo requests.
