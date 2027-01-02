# Quickstart: fetch market data

Make your first request for two symbols, inspect errors, and choose how to use the result.

## Install yahooquery

Use Python 3.11 or later. In an existing uv project, run `uv add yahooquery`. Alternatively, install the package in a virtual environment.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install "yahooquery==3.13.0"
python -c "import yahooquery as yq; print(yq.__version__)"
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`. Check that the printed version is `3.13.0`. No DataFrame library or Yahoo account is required for this example.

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

## Choose optional integrations

Install only the extras you need: `pandas`, `polars` or `arrow` for tables, `calendars` for exchange session labels, `stream` for streaming prices, or `mcp` for the local MCP server. For example, `uv add "yahooquery[polars]"`.

## Choose your next task

- [Configure either client](guide/configuration.md), including custom sessions and proxies.
- [Work with a portfolio](guide/index.md) and reuse one client across calls.
- [Convert results to pandas, Polars or Arrow](guide/frames.md), including nested data.
- [Select dates and corporate actions](guide/history.md) or [label overnight sessions](dates.md).
- [Explore metric names, quote fields and screeners offline](guide/discovery.md#explore-names-offline).
- [Compare financial statements](guide/financials.md) in long or wide form.
- [Stream price updates](guide/streaming.md) for one or more symbols.
- [Run requests with asyncio](guide/async.md) in a script or notebook.
- [Connect an MCP host](guide/mcp.md) to a local read-only server.
- [Connect Codex, Claude Code or your own agent](guide/mcp-agents.md).
- [Improve your MCP server](guide/mcp-observability/index.md) with optional intent, feedback and evaluation.
- [Look up a method signature](api.md) and its defaults.

## Markdown for agents

Start with the [3.13 Markdown index](https://dpguthrie.github.io/yahooquery/3.13/llms.txt) to find one task. The [combined 3.13 guide](https://dpguthrie.github.io/yahooquery/3.13/llms-full.txt) includes the API reference and migration guide. For `Ticker`, use the separate [2.x index](https://dpguthrie.github.io/yahooquery/2.x/llms.txt).
