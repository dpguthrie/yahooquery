# Fetch your first price history

Use the **yahooquery 3.8.0 package** to request data from Yahoo Finance’s unofficial endpoints. If your code uses the 2.x `Ticker` class, see [Migrating from 2.x](guide/migration.md).

## Install yahooquery

Use Python 3.11 or later. Install the package in a virtual environment.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install "yahooquery==3.8.0"
python -c "import yahooquery as yq; print(yq.__version__)"
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`. Check that the printed version is `3.8.0`. No DataFrame library or Yahoo account is required for this example.

## Compare two closing prices

Save this as `prices.py` and run `python prices.py`. It requests five days of daily bars for two symbols and prints the last available close for each.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["AAPL", "MSFT"], period="5d", events=None)

for symbol, error in bars.errors.items():
    print(symbol, error)

for symbol, rows in bars.data.items():
    if rows:
        last = rows[-1]
        print(symbol, last["date"], last["close"])
    else:
        print(symbol, "No bars in this period")
```

On success you’ll see a line for AAPL and another for MSFT. The date uses the exchange’s local time. A live bar can still change. If Yahoo omits one symbol, the other symbol’s bars remain available. See [handling failures](errors.md) for rate limits and session errors.

## Choose your next task

- [Configure either client](guide/configuration.md), including custom sessions and proxies.
- [Work with a portfolio](guide/index.md) and reuse one client across calls.
- [Convert results to pandas or Polars](guide/frames.md), including nested data.
- [Select dates and corporate actions](guide/history.md) or [label overnight sessions](dates.md).
- [Explore metric names, quote fields and screeners offline](guide/discovery.md#explore-names-offline).
- [Compare financial statements](guide/financials.md) in long or wide form.
- [Stream price updates](guide/streaming.md) for one or more symbols.
- [Run requests with asyncio](guide/async.md) in a script or notebook.
- [Connect an MCP host](guide/mcp.md) to a local read-only server.
- [Improve your MCP server](guide/mcp-observability.md) with optional intent, feedback and evaluation.
- [Look up a method signature](api.md) and its defaults.

## Markdown for agents

Start with the [3.8 Markdown index](https://dpguthrie.github.io/yahooquery/3.8/llms.txt) to find one task. The [combined 3.8 guide](https://dpguthrie.github.io/yahooquery/3.8/llms-full.txt) includes the API reference and migration guide. For `Ticker`, use the separate [2.x index](https://dpguthrie.github.io/yahooquery/2.x/llms.txt).
